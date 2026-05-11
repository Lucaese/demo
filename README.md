# 魔域世界端游 · 角色名跨区搜索工具

输入一个名字,自动到**官网**爬取所有区服的角色列表,返回相同 / 相似的角色名所在的区。

- 数据源:[魔域世界官网 mysj.99.com](https://mysj.99.com/)
- 技术栈:Python + requests + BeautifulSoup
- 双模式:命令行 + Web 界面
- 支持完全匹配、包含匹配、模糊相似度匹配

---

## ⚠️ 配置前必读

**截至 2026-05,《魔域世界》(2024-12 首测的新端游)官网 `mysj.99.com` 尚未确认有公开的「角色查询」页面。** 本仓库提供的是**爬虫骨架**,把以下内容做成 `config.json` 可配置项:

- 区服列表的 URL / CSS selector
- 角色查询的 URL 模板 / 解析规则
- 请求头 / Cookie

`config.json` 中的 URL 和 selector **目前都是占位示例**,你需要自己:

1. 打开浏览器访问 [mysj.99.com](https://mysj.99.com/),或登录玩家中心,找到真实的角色查询入口
2. 按 F12 → Network,记下:
   - 区服列表的 URL 和返回结构(或直接在 `config.servers.list` 里手工填写)
   - 角色查询的 URL、参数名(`server_id` / `name` 等)、HTTP 方法
   - 返回页面的 HTML 结构(每条角色对应的 CSS selector)
3. 把这些信息填入 `config.json`
4. 运行工具

如果官网没有提供这样的查询接口,本工具就无法工作 —— 这是数据源问题,不是代码问题。

---

## 安装

```bash
pip install requests beautifulsoup4
```

## 使用

### Web 界面

```bash
python name_search.py serve --port 8000
```

浏览器打开 `http://localhost:8000`。

### 命令行

```bash
python name_search.py search "夜雨秋"
python name_search.py search "夜雨" --threshold 0.5 --limit 20
```

输出:

```
已查询 12 个区服,匹配 4 条结果:

区服                    角色名                    相似度      类型
----------------------------------------------------------------------
电信一区-火神山         夜雨秋                  100.0%   exact
电信二区-龙图腾         夜雨秋                  100.0%   exact
网通二区-万兽朝凰       夜雨秋色                 75.0%   contains
电信二区-龙图腾         夜雨愁                   66.7%   fuzzy
```

## config.json 字段说明

```jsonc
{
  "base_url": "https://mysj.99.com",
  "timeout": 15,
  "headers": { /* 请求头, UA / Referer / Cookie 等反爬伪装 */ },
  "cookies": { /* 登录态 Cookie, 抓包后填入 */ },

  "servers": {
    "url": "区服列表页 URL",
    "selector": "CSS 选择器, 定位每个区服元素",
    "id_attr": "区服 ID 所在的 HTML 属性, 如 data-id",
    "name_attr": "区服名所在属性 (null 则取 .text)",
    "list": [ /* 也可直接预置, 跳过爬取 */ ]
  },

  "query": {
    "url_template": "查询 URL 模板, 占位符 {server_id} {server_name} {name}",
    "method": "GET 或 POST",
    "data_template": { /* POST 表单字段 */ },
    "row_selector": "每条角色结果的容器",
    "name_selector": "角色名子元素",
    "extra_fields": { "level": "...", "profession": "..." }
  }
}
```

## 匹配规则

- **完全匹配 (exact)** —— 大小写不敏感的完全一致
- **包含匹配 (contains)** —— 互为子串(如 "夜雨" ↔ "夜雨秋色")
- **模糊匹配 (fuzzy)** —— 基于 `difflib.SequenceMatcher` 的编辑距离相似度
- `--threshold` 控制最低相似度,默认 0.6

## 合规提示

爬取频率请保持克制(本工具默认 8 线程并发),避免对官网造成压力。请遵守官网 robots.txt 与服务条款。
