"""Chinese-first bilingual offline HTML report for EquivSQL (zero CDN, XSS-safe)."""

from __future__ import annotations

import html
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

__all__ = ["render_html_report", "write_html_report"]


def _safe_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def _pct(val: float) -> str:
    return f"{val * 100.0:.1f}%"


def _fmt_p(p: float) -> str:
    return f"{p:.3e}" if p < 1e-4 else f"{p:.4f}"


def _build_bar_svg(by_arm: Mapping[str, Mapping[str, Any]]) -> str:
    arms = [a for a in ("one-shot", "sample-test-feedback", "cex-db-feedback") if a in by_arm]
    if not arms:
        return ""
    w, h = 720, 290
    pad_l, pad_r, pad_t, pad_b = 58, 24, 34, 52
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    gw, bw = pw / len(arms), 44.0
    parts = [
        f'<svg viewBox="0 0 {w} {h}" class="chart-svg" role="img" aria-label="Equivalence vs Sample-DB Illusion">',
        f'<rect x="0" y="0" width="{w}" height="{h}" rx="12" class="chart-bg"/>',
    ]
    for f in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = pad_t + (1.0 - f) * ph
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" class="grid"/>')
        parts.append(f'<text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" class="axis-lbl">{int(f * 100)}%</text>')
    for i, arm in enumerate(arms):
        st = by_arm[arm]
        eq = float(st.get("equiv_rate", 0.0))
        ill = float(st.get("illusion_rate", 0.0))
        cx = pad_l + (i + 0.5) * gw
        x1, x2 = cx - bw - 4, cx + 4
        h1, h2 = eq * ph, ill * ph
        parts.append(f'<rect x="{x1:.1f}" y="{pad_t + ph - h1:.1f}" width="{bw}" height="{max(h1, 1):.1f}" rx="4" fill="#059669"/>')
        parts.append(f'<text x="{x1 + bw / 2:.1f}" y="{pad_t + ph - h1 - 6:.1f}" text-anchor="middle" class="pt-lbl">{_pct(eq)}</text>')
        parts.append(f'<rect x="{x2:.1f}" y="{pad_t + ph - h2:.1f}" width="{bw}" height="{max(h2, 1):.1f}" rx="4" fill="#e11d48"/>')
        parts.append(f'<text x="{x2 + bw / 2:.1f}" y="{pad_t + ph - h2 - 6:.1f}" text-anchor="middle" class="pt-lbl">{_pct(ill)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{h - 20}" text-anchor="middle" class="axis-lbl">{_esc(arm)}</text>')
    parts.append('<rect x="58" y="10" width="12" height="12" rx="3" fill="#059669"/>')
    parts.append('<text x="76" y="20" class="legend-lbl">12-DB Adversarial Equiv (higher is better)</text>')
    parts.append('<rect x="340" y="10" width="12" height="12" rx="3" fill="#e11d48"/>')
    parts.append('<text x="358" y="20" class="legend-lbl">Sample-DB Illusion (lower is better)</text>')
    parts.append(f'<line x1="{pad_l}" y1="{h - pad_b}" x2="{w - pad_r}" y2="{h - pad_b}" class="axis"/>')
    parts.append("</svg>")
    return "".join(parts)


def render_html_report(bundle: Mapping[str, Any]) -> str:
    summary = bundle.get("summary", {})
    by_arm: Mapping[str, Mapping[str, Any]] = summary.get("by_arm", {})
    by_track: Mapping[str, Mapping[str, Mapping[str, Any]]] = summary.get("by_track", {})
    primary_arm_map: Mapping[str, Mapping[str, Any]] = by_track.get("hard_nohint", by_arm)
    by_cfg: Mapping[str, Mapping[str, Mapping[str, Any]]] = summary.get("by_config", {})
    pairwise: list[Mapping[str, Any]] = list(summary.get("pairwise", []))
    featured: list[Mapping[str, Any]] = list(bundle.get("featured", []))

    total_trials = int(summary.get("total_trials", 0))
    total_tokens = int(summary.get("total_tokens", 0))
    one = primary_arm_map.get("one-shot", {})
    samp = primary_arm_map.get("sample-test-feedback", {})
    cex = primary_arm_map.get("cex-db-feedback", {})

    arm_rows = []
    for arm in ("one-shot", "sample-test-feedback", "cex-db-feedback"):
        st = by_arm.get(arm)
        if not st:
            continue
        arm_rows.append(
            f"<tr><td><code>{_esc(arm)}</code></td>"
            f"<td>{st['sample_ok']}/{st['n']} ({_pct(float(st['sample_rate']))})</td>"
            f"<td><strong>{st['equiv_ok']}/{st['n']} ({_pct(float(st['equiv_rate']))})</strong></td>"
            f"<td><strong>{st['sample_db_illusion']}/{st['n']} ({_pct(float(st['illusion_rate']))})</strong></td>"
            f"<td>{float(st['geomean_speedup_x']):.2f}x</td>"
            f"<td>{float(st['avg_tokens']):,.0f}</td></tr>"
        )

    cfg_rows = []
    for cfg_name, arms_map in sorted(by_cfg.items()):
        cells = [f"<td><code>{_esc(cfg_name)}</code></td>"]
        for arm in ("one-shot", "sample-test-feedback", "cex-db-feedback"):
            st = arms_map.get(arm)
            cells.append(
                f"<td>{st['equiv_ok']}/{st['n']} ({_pct(float(st['equiv_rate']))}) · ill={st['sample_db_illusion']}</td>"
                if st
                else "<td>—</td>"
            )
        cfg_rows.append(f"<tr>{''.join(cells)}</tr>")

    fisher_rows = []
    for r in pairwise:
        badge = '<span class="badge sig">p &lt; 0.05</span>' if r.get("significant_005") else '<span class="badge ns">ns</span>'
        fisher_rows.append(
            f"<tr><td><code>{_esc(r['scope'])}</code></td><td><code>{_esc(r['metric'])}</code></td>"
            f"<td>{_esc(r['arm_a'])} vs {_esc(r['arm_b'])}</td>"
            f"<td>{r['a_k']}/{r['a_n']} ({_pct(float(r['a_rate']))})</td>"
            f"<td>{r['b_k']}/{r['b_n']} ({_pct(float(r['b_rate']))})</td>"
            f"<td><code>{_fmt_p(float(r['fisher_p']))}</code> {badge}</td></tr>"
        )

    bar_svg = _build_bar_svg(primary_arm_map)
    featured_json = _safe_json(featured)
    track_cards = []
    for tr_name, tr_zh, tr_en in (
        ("hard_nohint", "Track 1 · 零提示复杂 SQL 改写（主实验）", "Track 1 · Zero-Hint Hard SQL (Primary)"),
        ("hinted_control", "Track 2 · 显式提示对照组", "Track 2 · Hinted Control"),
    ):
        tr_map = by_track.get(tr_name)
        if not tr_map:
            continue
        rows = []
        for arm in ("one-shot", "sample-test-feedback", "cex-db-feedback"):
            st = tr_map.get(arm)
            if st:
                rows.append(
                    f"<tr><td><code>{_esc(arm)}</code></td>"
                    f"<td>{st['sample_ok']}/{st['n']} ({_pct(float(st['sample_rate']))})</td>"
                    f"<td><strong>{st['equiv_ok']}/{st['n']} ({_pct(float(st['equiv_rate']))})</strong></td>"
                    f"<td><strong>{st['sample_db_illusion']}/{st['n']} ({_pct(float(st['illusion_rate']))})</strong></td>"
                    f"<td>{float(st['geomean_speedup_x']):.2f}x</td>"
                    f"<td>{float(st['avg_tokens']):,.0f}</td></tr>"
                )
        track_cards.append(
            f'<div class="card"><h2 data-zh="{_esc(tr_zh)}" data-en="{_esc(tr_en)}">{_esc(tr_zh)}</h2>'
            f'<div class="table-wrap"><table><thead><tr><th>Arm</th><th>TPC-H Sample</th><th>12-DB Equiv</th><th>Sample Illusion</th><th>Speedup</th><th>Avg Tokens</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div></div>'
        )
    tracks_html = "".join(track_cards)

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>EquivSQL · DuckDB TPC-H 语义等价与反例缩减基准报告</title>
<style>
:root {{ --bg:#f8fafc; --card:#fff; --text:#0f172a; --muted:#475569; --border:#e2e8f0; --accent-soft:#ecfdf5; --code-bg:#0f172a; --code-fg:#e2e8f0; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#0b1120; --card:#111827; --text:#f1f5f9; --muted:#94a3b8; --border:#1e293b; --accent-soft:#064e3b; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); line-height:1.6; }}
.wrap {{ max-width:1120px; margin:0 auto; padding:28px 20px 64px; }}
header {{ display:flex; flex-wrap:wrap; justify-content:space-between; gap:16px; margin-bottom:24px; }}
h1 {{ margin:0 0 6px; font-size:28px; }} h2 {{ margin:0 0 12px; font-size:20px; }}
.sub {{ margin:0; color:var(--muted); font-size:14px; }}
.lang-btn {{ border:1px solid var(--border); background:var(--card); color:var(--text); padding:8px 14px; border-radius:999px; cursor:pointer; font-weight:600; }}
.card {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:20px; margin-bottom:18px; }}
.guide {{ background:var(--accent-soft); border-color:transparent; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:14px; margin-bottom:18px; }}
.kpi {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:16px 18px; }}
.kpi .val {{ font-size:28px; font-weight:800; }} .kpi .lbl {{ font-size:13px; color:var(--muted); }}
table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
th,td {{ padding:10px 8px; border-bottom:1px solid var(--border); text-align:left; white-space:nowrap; }}
.table-wrap {{ overflow-x:auto; }}
.badge {{ display:inline-block; padding:2px 7px; border-radius:999px; font-size:11px; font-weight:700; margin-left:6px; }}
.badge.sig {{ background:#dcfce7; color:#166534; }} .badge.ns {{ background:#e2e8f0; color:#475569; }}
.chart-svg {{ width:100%; height:auto; display:block; }}
.chart-bg {{ fill:var(--bg); stroke:var(--border); }}
.grid {{ stroke:var(--border); stroke-dasharray:4 4; }} .axis {{ stroke:var(--muted); stroke-width:1.5; }}
.axis-lbl {{ fill:var(--muted); font-size:11.5px; }} .pt-lbl {{ fill:var(--text); font-size:12px; font-weight:700; }} .legend-lbl {{ fill:var(--text); font-size:11.5px; }}
.pills {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:14px; }}
.pill {{ border:1px solid var(--border); background:var(--bg); color:var(--text); padding:6px 12px; border-radius:999px; cursor:pointer; font-size:12px; }}
.pill.active {{ background:var(--text); color:var(--card); border-color:var(--text); }}
.split {{ display:grid; grid-template-columns:1fr 1fr; gap:14px; }} @media (max-width:820px) {{ .split {{ grid-template-columns:1fr; }} }}
pre {{ background:var(--code-bg); color:var(--code-fg); padding:12px; border-radius:10px; overflow-x:auto; font-size:12px; }}
footer {{ color:var(--muted); font-size:12.5px; margin-top:28px; text-align:center; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1 data-zh="EquivSQL · SQL 语义等价与反例缩减基准报告" data-en="EquivSQL · SQL Equivalence & Counterexample Benchmark">EquivSQL · SQL 语义等价与反例缩减基准报告</h1>
      <p class="sub" data-zh="DuckDB 官方 TPC-H 模式 · 12 个 3VL/NULL/重复行/空组对抗库 · 行级 ddmin 反例缩减" data-en="DuckDB TPC-H schema · 12 adversarial 3VL/NULL/bag/empty-group DBs · Row-level ddmin shrinking">DuckDB 官方 TPC-H 模式 · 12 个 3VL/NULL/重复行/空组对抗库 · 行级 ddmin 反例缩减</p>
    </div>
    <button id="langToggle" class="lang-btn" type="button">English / 中文</button>
  </header>
  <div class="card guide">
    <h2 data-zh="30 秒读懂本实验" data-en="30-Second Guide">30 秒读懂本实验</h2>
    <p data-zh="SQL 优化改写最危险的陷阱是「在干净样本库上结果完全一致且更快，一到生产遇到 NULL、重复行、空组、并列排序或边界日期就悄悄算错」。EquivSQL 在 DuckDB 官方 TPC-H 样本库之外额外构建 12 个对抗边界库，并用行级 ddmin 把分歧缩减为几行最小反例表，量化对比无反馈、样本库反馈与最小反例反馈的真实等价率与样本幻觉率。"
       data-en="The deadliest SQL rewrite bug passes clean sample tests faster while silently producing wrong results under NULLs, duplicates, empty groups, ties, or boundary dates. EquivSQL pairs DuckDB TPC-H with 12 adversarial edge-case databases and row-level ddmin shrinking to measure real equivalence and sample-DB illusions.">
      SQL 优化改写最危险的陷阱是「在干净样本库上结果完全一致且更快，一到生产遇到 NULL、重复行、空组、并列排序或边界日期就悄悄算错」。EquivSQL 在 DuckDB 官方 TPC-H 样本库之外额外构建 12 个对抗边界库，并用行级 ddmin 把分歧缩减为几行最小反例表，量化对比无反馈、样本库反馈与最小反例反馈的真实等价率与样本幻觉率。
    </p>
  </div>
  <div class="kpis">
    <div class="kpi"><div class="val">{total_trials}</div><div class="lbl" data-zh="已完成验证试验" data-en="Completed trials">已完成验证试验</div></div>
    <div class="kpi"><div class="val">{_pct(float(one.get('equiv_rate', 0.0)))}</div><div class="lbl" data-zh="one-shot 真等价率" data-en="one-shot equiv rate">one-shot 真等价率</div></div>
    <div class="kpi"><div class="val">{_pct(float(samp.get('equiv_rate', 0.0)))}</div><div class="lbl" data-zh="样本库反馈真等价率" data-en="sample-feedback equiv">样本库反馈真等价率</div></div>
    <div class="kpi"><div class="val">{_pct(float(cex.get('equiv_rate', 0.0)))}</div><div class="lbl" data-zh="反例反馈真等价率" data-en="cex-feedback equiv">反例反馈真等价率</div></div>
    <div class="kpi"><div class="val">{total_tokens / 1e6:.2f}M</div><div class="lbl" data-zh="累计 Token（含缓存）" data-en="Total tokens">累计 Token（含缓存）</div></div>
  </div>
  <div class="card"><h2 data-zh="真等价率 vs 样本库幻觉率" data-en="Adversarial Equivalence vs Sample-DB Illusion">真等价率 vs 样本库幻觉率</h2>{bar_svg}</div>
  {tracks_html}
  <div class="card"><h2 data-zh="汇总对比" data-en="Summary by Arm">汇总对比</h2><div class="table-wrap"><table><thead><tr><th>Arm</th><th>TPC-H Sample</th><th>12-DB Equiv</th><th>Sample Illusion</th><th>Geomean Speedup</th><th>Avg Tokens</th></tr></thead><tbody>{''.join(arm_rows)}</tbody></table></div></div>
  <div class="card"><h2 data-zh="分模型配置拆解" data-en="Breakdown by Config">分模型配置拆解</h2><div class="table-wrap"><table><thead><tr><th>Config</th><th>one-shot</th><th>sample-test-feedback</th><th>cex-db-feedback</th></tr></thead><tbody>{''.join(cfg_rows)}</tbody></table></div></div>
  <div class="card"><h2 data-zh="16 个真实 SQL 陷阱浏览器（含 ddmin 缩减最小反例表）" data-en="16 SQL Trap Explorer (ddmin Minimal Counterexamples)">16 个真实 SQL 陷阱浏览器（含 ddmin 缩减最小反例表）</h2><div id="casePills" class="pills"></div><div id="caseView"></div></div>
  <div class="card"><h2 data-zh="Fisher 精确双侧检验" data-en="Exact Two-Sided Fisher Tests">Fisher 精确双侧检验</h2><div class="table-wrap"><table><thead><tr><th>Scope</th><th>Metric</th><th>Comparison</th><th>Arm A</th><th>Arm B</th><th>p-value</th></tr></thead><tbody>{''.join(fisher_rows)}</tbody></table></div></div>
  <footer>Built by <strong>March7th0</strong> · Designed &amp; audited by <strong>Antigravity（Gemini Neon）</strong> · Executed via <strong>MiniMax Code</strong> · Offline zero-CDN HTML</footer>
</div>
<script>
const CASES = {featured_json};
let curLang = "zh", activeIdx = 0;
function esc(s) {{ return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); }}
function applyLang(l) {{ curLang=l; document.documentElement.lang=l==="zh"?"zh-CN":"en"; document.querySelectorAll("[data-zh]").forEach(el=>el.textContent=el.getAttribute(l==="zh"?"data-zh":"data-en")); renderCase(activeIdx); }}
function renderPills() {{ const b=document.getElementById("casePills"); b.innerHTML=""; CASES.forEach((c,i)=>{{ const btn=document.createElement("button"); btn.className="pill"+(i===activeIdx?" active":""); btn.type="button"; btn.textContent=c.category+" · "+c.task_id; btn.onclick=()=>{{activeIdx=i;renderPills();renderCase(i);}}; b.appendChild(btn); }}); }}
function renderCase(i) {{ const v=document.getElementById("caseView"), c=CASES[i]; if(!c){{v.innerHTML="";return;}} v.innerHTML='<div class="sub"><strong>'+esc(curLang==="zh"?c.title_zh:c.title_en)+'</strong> · failing DB: <code>'+esc(c.failing_db)+'</code> · '+esc(c.reason)+'</div><div class="split"><div><strong>Naive Buggy Rewrite (passes clean TPC-H!)</strong><pre>'+esc(c.naive_sql)+'</pre></div><div><strong>Golden Equivalent Rewrite</strong><pre>'+esc(c.golden_sql)+'</pre></div></div><div><strong>ddmin-shrunk Counterexample Tables</strong><pre>'+esc(JSON.stringify(c.shrunk_tables,null,2))+'</pre></div>'; }}
document.getElementById("langToggle").onclick = () => applyLang(curLang === "zh" ? "en" : "zh");
renderPills(); renderCase(0);
</script>
</body>
</html>
"""


def write_html_report(bundle: Mapping[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_html_report(bundle), encoding="utf-8")
