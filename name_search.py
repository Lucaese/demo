"""魔域世界端游 - 角色名跨区搜索工具(官网爬虫版)

数据来源:魔域世界官网 https://mysj.99.com/

【重要说明】
截至目前(2026-05),魔域世界官网尚未确认是否有公开的角色查询页。
本工具为「面向官网的爬虫骨架」,把以下内容做成 config.json 的配置项:
  - 区服列表来源 URL + 解析规则
  - 角色查询 URL 模板 + 解析规则
  - 请求头 / Cookie

使用前请:
  1. 浏览器打开官网,找到真实的角色查询页(或抓包定位查询接口)
  2. 把 URL、CSS selector、字段名填入 config.json
  3. 再运行本工具

依赖:
  pip install requests beautifulsoup4
"""

import argparse
import concurrent.futures
import difflib
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse, quote

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("缺少依赖,请先安装: pip install requests beautifulsoup4", file=sys.stderr)
    sys.exit(1)


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_config():
    if not os.path.exists(CONFIG_PATH):
        print(f"配置文件不存在: {CONFIG_PATH}", file=sys.stderr)
        sys.exit(1)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def make_session(cfg):
    s = requests.Session()
    s.headers.update(cfg.get("headers", {}))
    cookies = cfg.get("cookies", {})
    for k, v in cookies.items():
        s.cookies.set(k, v)
    return s


def fetch_servers(session, cfg):
    """从官网拉取所有区服列表。

    config.servers:
      url:       区服列表页 URL
      selector:  CSS 选择器,定位每个区服元素
      name_attr: 区服名取自该属性 (默认取 .text)
      id_attr:   区服 ID 所在属性 (用于后续查询)
    """
    sc = cfg["servers"]
    # 允许用户在 config 中直接预置 servers 列表跳过抓取
    if "list" in sc and sc["list"]:
        return sc["list"]
    resp = session.get(sc["url"], timeout=cfg.get("timeout", 15))
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    servers = []
    for el in soup.select(sc["selector"]):
        name = el.get(sc["name_attr"]) if sc.get("name_attr") else el.get_text(strip=True)
        sid = el.get(sc["id_attr"]) if sc.get("id_attr") else name
        if name and sid:
            servers.append({"id": sid, "name": name})
    return servers


def search_in_server(session, cfg, server, query):
    """在单个区服中查询角色名,返回 [{server, name, level?, profession?, ...}]。

    config.query:
      url_template:   URL 模板,占位符 {server_id} {server_name} {name}
      method:         GET / POST
      data_template:  POST 时的表单模板(同上占位符)
      row_selector:   每条角色结果的容器选择器
      name_selector:  角色名子元素选择器
      extra_fields:   { 字段名: CSS 选择器 } —— 额外字段
    """
    qc = cfg["query"]
    placeholders = {
        "server_id": quote(str(server["id"])),
        "server_name": quote(server["name"]),
        "name": quote(query),
    }
    url = qc["url_template"].format(**placeholders)
    method = qc.get("method", "GET").upper()
    try:
        if method == "POST":
            data = {k: v.format(**placeholders) for k, v in qc.get("data_template", {}).items()}
            resp = session.post(url, data=data, timeout=cfg.get("timeout", 15))
        else:
            resp = session.get(url, timeout=cfg.get("timeout", 15))
        resp.raise_for_status()
    except requests.RequestException as e:
        return [{"server": server["name"], "error": str(e)}]

    soup = BeautifulSoup(resp.text, "html.parser")
    results = []
    for row in soup.select(qc["row_selector"]):
        name_el = row.select_one(qc["name_selector"])
        if not name_el:
            continue
        item = {"server": server["name"], "name": name_el.get_text(strip=True)}
        for field, sel in qc.get("extra_fields", {}).items():
            sub = row.select_one(sel)
            item[field] = sub.get_text(strip=True) if sub else None
        results.append(item)
    return results


def similarity(a, b):
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def classify(query, name):
    q, n = query.lower(), name.lower()
    if q == n:
        return "exact", 1.0
    if q in n or n in q:
        score = min(len(q), len(n)) / max(len(q), len(n))
        return "contains", max(score, 0.75)
    return "fuzzy", similarity(q, n)


def cross_server_search(query, cfg, threshold=0.6, limit=100, max_workers=8):
    session = make_session(cfg)
    servers = fetch_servers(session, cfg)
    if not servers:
        return {"error": "未获取到区服列表,请检查 config.servers 配置", "results": []}

    all_hits = []
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(search_in_server, session, cfg, s, query): s for s in servers}
        for fut in concurrent.futures.as_completed(futures):
            for hit in fut.result():
                if "error" in hit:
                    errors.append(hit)
                else:
                    all_hits.append(hit)

    scored = []
    for hit in all_hits:
        match_type, score = classify(query, hit["name"])
        if score >= threshold:
            hit["match_type"] = match_type
            hit["score"] = score
            scored.append(hit)
    scored.sort(key=lambda r: (-r["score"], r["server"], r["name"]))
    return {"results": scored[:limit], "errors": errors, "server_count": len(servers)}


def cmd_search(args):
    cfg = load_config()
    out = cross_server_search(args.query, cfg, threshold=args.threshold, limit=args.limit)
    if out.get("error"):
        print(out["error"], file=sys.stderr)
        return 1
    results = out["results"]
    print(f"已查询 {out['server_count']} 个区服,匹配 {len(results)} 条结果:\n")
    if not results:
        print(f"没有相似度 >= {args.threshold} 的角色名")
    else:
        print(f"{'区服':<24}{'角色名':<24}{'相似度':<10}{'类型'}")
        print("-" * 70)
        for r in results:
            print(f"{r['server']:<24}{r['name']:<24}{r['score']*100:>6.1f}%   {r['match_type']}")
    if out["errors"]:
        print(f"\n[warning] {len(out['errors'])} 个区服请求出错", file=sys.stderr)
    return 0


INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>魔域世界 · 角色名跨区搜索</title>
<style>
* { box-sizing: border-box; }
body { font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
       background: #1a1a2e; color: #e4e4e7; margin: 0; padding: 20px; }
.container { max-width: 900px; margin: 0 auto; }
h1 { text-align: center; color: #f59e0b; letter-spacing: 2px; }
.search-box { display: flex; gap: 10px; margin: 20px 0; }
input[type=text] { flex: 1; padding: 12px 16px; font-size: 16px;
                   background: #2d2d44; border: 1px solid #444; color: #fff; border-radius: 6px; }
input[type=text]:focus { outline: none; border-color: #f59e0b; }
button { padding: 12px 24px; font-size: 16px; background: #f59e0b;
         color: #1a1a2e; border: none; border-radius: 6px; cursor: pointer; font-weight: bold; }
button:hover { background: #fbbf24; }
button:disabled { background: #555; cursor: not-allowed; }
.options { display: flex; gap: 16px; font-size: 14px; color: #a1a1aa; margin-bottom: 20px; }
.options input[type=number] { width: 70px; padding: 4px 8px; background: #2d2d44;
                              border: 1px solid #444; color: #fff; border-radius: 4px; }
.stats { color: #a1a1aa; margin: 10px 0; }
table { width: 100%; border-collapse: collapse; background: #2d2d44; border-radius: 6px; overflow: hidden; }
th, td { padding: 10px 14px; text-align: left; border-bottom: 1px solid #3d3d5c; }
th { background: #3d3d5c; color: #f59e0b; }
tr:hover td { background: #353555; }
.tag { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: bold; }
.tag-exact { background: #16a34a; color: #fff; }
.tag-contains { background: #2563eb; color: #fff; }
.tag-fuzzy { background: #7c3aed; color: #fff; }
.empty { text-align: center; color: #71717a; padding: 40px; }
.hint { color: #71717a; font-size: 13px; text-align: center; margin-top: 30px; }
</style></head><body>
<div class="container">
  <h1>魔域世界 · 角色名跨区搜索</h1>
  <div class="search-box">
    <input type="text" id="q" placeholder="输入角色名" autofocus>
    <button id="btn" onclick="doSearch()">搜索</button>
  </div>
  <div class="options">
    <label>相似度阈值 <input type="number" id="threshold" value="0.6" step="0.05" min="0" max="1"></label>
    <label>结果上限 <input type="number" id="limit" value="100" min="1" max="500"></label>
  </div>
  <div id="stats" class="stats"></div>
  <div id="results"></div>
  <div class="hint">数据来源: mysj.99.com 官网爬取 · 配置见 config.json</div>
</div>
<script>
const tagMap = { exact: "完全匹配", contains: "包含匹配", fuzzy: "相似匹配" };
async function doSearch() {
  const q = document.getElementById("q").value.trim();
  if (!q) return;
  const btn = document.getElementById("btn"); btn.disabled = true; btn.textContent = "搜索中…";
  const threshold = document.getElementById("threshold").value;
  const limit = document.getElementById("limit").value;
  const stats = document.getElementById("stats"); const results = document.getElementById("results");
  results.innerHTML = ""; stats.textContent = "正在爬取各区服…";
  try {
    const resp = await fetch(`/api/search?q=${encodeURIComponent(q)}&threshold=${threshold}&limit=${limit}`);
    const data = await resp.json();
    if (data.error) { stats.textContent = ""; results.innerHTML = `<div class="empty">${escapeHtml(data.error)}</div>`; return; }
    if (!data.results || data.results.length === 0) {
      stats.textContent = `已查询 ${data.server_count || 0} 个区服`;
      results.innerHTML = '<div class="empty">未找到匹配的角色名</div>'; return;
    }
    stats.textContent = `已查询 ${data.server_count} 个区服 · 匹配 ${data.results.length} 条`;
    const rows = data.results.map(r => `<tr>
      <td>${escapeHtml(r.server)}</td>
      <td><strong>${escapeHtml(r.name)}</strong></td>
      <td>${(r.score*100).toFixed(1)}%</td>
      <td><span class="tag tag-${r.match_type}">${tagMap[r.match_type]}</span></td>
    </tr>`).join("");
    results.innerHTML = `<table><thead><tr><th>区服</th><th>角色名</th><th>相似度</th><th>匹配</th></tr></thead><tbody>${rows}</tbody></table>`;
  } finally { btn.disabled = false; btn.textContent = "搜索"; }
}
function escapeHtml(s) { return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
document.getElementById("q").addEventListener("keydown", e => { if (e.key === "Enter") doSearch(); });
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    cfg = None

    def log_message(self, format, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), format % args))

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._respond(200, "text/html; charset=utf-8", INDEX_HTML.encode("utf-8"))
            return
        if parsed.path == "/api/search":
            params = parse_qs(parsed.query)
            q = params.get("q", [""])[0]
            try:
                threshold = float(params.get("threshold", ["0.6"])[0])
            except ValueError:
                threshold = 0.6
            try:
                limit = int(params.get("limit", ["100"])[0])
            except ValueError:
                limit = 100
            out = cross_server_search(q, self.cfg, threshold=threshold, limit=limit)
            body = json.dumps(out, ensure_ascii=False).encode("utf-8")
            self._respond(200, "application/json; charset=utf-8", body)
            return
        self._respond(404, "text/plain", b"not found")

    def _respond(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def cmd_serve(args):
    cfg = load_config()
    Handler.cfg = cfg
    server = HTTPServer((args.host, args.port), Handler)
    print(f"服务已启动: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


def main():
    parser = argparse.ArgumentParser(description="魔域世界端游 - 角色名跨区搜索(官网爬虫)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("search", help="命令行搜索")
    p1.add_argument("query")
    p1.add_argument("--threshold", type=float, default=0.6)
    p1.add_argument("--limit", type=int, default=100)
    p1.set_defaults(func=cmd_search)

    p2 = sub.add_parser("serve", help="启动 Web 界面")
    p2.add_argument("--host", default="0.0.0.0")
    p2.add_argument("--port", type=int, default=8000)
    p2.set_defaults(func=cmd_serve)

    args = parser.parse_args()
    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()
