/* 编制通 · 事业单位招聘数据平台 前端 */
(function () {
  "use strict";

  const state = {
    meta: null,
    province: "",
    city: "扬州",
    year: 2026,
    myEdu: "本科",
    myStatus: "非应届毕业生",
    keyword: "",
    education: [],
    major: [],
    category: [],
    status: [],
    origin: [],
    sort: "default",
    page: 1,
    pageSize: 20,
    last: null,
  };

  const $ = (id) => document.getElementById(id);

  const STATIC = !!window.STATIC_MODE;
  const ORIGIN_LABEL = { live: "正式采集", demo: "演示数据" };
  const CATEGORY_SHORT = { "专业技术岗": "专技", "管理岗": "管理", "工勤技能岗": "工勤" };

  /* 筛选口径全部来自 meta.rules（服务端 core/rules.py 定义、build_static 导出），
     前端不再自己维护学历档位、应届容许值、分面顺序等常量。 */
  function RULES() {
    return (state.meta && state.meta.rules) || {};
  }

  /* ---------- 静态模式：在浏览器内完成检索 ---------- */
  function splitSel(v) {
    if (!v) return [];
    return Array.isArray(v) ? v.filter(Boolean) : String(v).split(",").filter(Boolean);
  }

  function staticSearch(q) {
    const D = window.__DATA__;
    const R = RULES();
    const city = (q.city || "扬州").trim();
    const year = Number(q.year || 2026);
    const province = (q.province || "").trim();
    const keyword = (q.keyword || "").trim().toLowerCase();
    const page = Math.max(Number(q.page || 1), 1);
    // 导出时 q.all 让分页失效，直接返回全量
    const pageSize = q.all ? 1e6 : Math.min(Math.max(Number(q.page_size || 20), 5), 200);

    let rows = D.positions.filter((p) => p.city === city && p.year === year &&
      (!province || p.province === province));
    if (keyword) {
      rows = rows.filter((r) => [r.unit, r.name, r.major_req, r.code, r.dept]
        .some((v) => (v || "").toLowerCase().includes(keyword)));
    }
    const base = rows.slice();

    const eduRank = R.edu_rank || {};
    if (q.my_edu) {
      const lim = eduRank[q.my_edu] || 4;
      rows = rows.filter((r) => (eduRank[r.edu_level || "不限"] || 0) <= lim);
    }
    const statusAllowed = R.status_allowed || {};
    if (statusAllowed[q.my_status]) {
      const allowed = statusAllowed[q.my_status];
      rows = rows.filter((r) => allowed.includes(r.fresh_policy || "不限应届"));
    }

    const anyOf = (sel, val) => sel.some((s) => (val || "").includes(s));
    const eduSel = splitSel(q.education);
    const freshSel = splitSel(q.fresh);
    const majorSel = splitSel(q.major);
    const catSel = splitSel(q.category);
    const statusSel = splitSel(q.status);
    const originSel = splitSel(q.origin);
    if (eduSel.length) rows = rows.filter((r) => anyOf(eduSel, r.edu_level));
    if (freshSel.length) rows = rows.filter((r) => anyOf(freshSel, r.fresh_policy));
    if (majorSel.length) rows = rows.filter((r) => anyOf(majorSel, r.major_cat));
    if (catSel.length) rows = rows.filter((r) => anyOf(catSel, r.category));
    if (statusSel.length) rows = rows.filter((r) => anyOf(statusSel, r.fill_status));
    if (originSel.length) rows = rows.filter((r) => anyOf(originSel, r.data_origin));

    const order = {};
    (R.status_options || []).forEach((s, i) => { order[s] = i; });
    const sort = (R.sort_options || []).some((o) => o.value === q.sort) ? q.sort : "default";
    if (sort === "plan_desc") rows.sort((a, b) => (b.plan_count || 0) - (a.plan_count || 0));
    else if (sort === "fill_asc") rows.sort((a, b) => (a.fill_rate || 0) - (b.fill_rate || 0));
    else if (sort === "fill_desc") rows.sort((a, b) => (b.fill_rate || 0) - (a.fill_rate || 0));
    else if (sort === "applied_desc") rows.sort((a, b) => (b.applied_count || 0) - (a.applied_count || 0));
    else rows.sort((a, b) => (order[a.fill_status] ?? 9) - (order[b.fill_status] ?? 9)
      || String(a.unit).localeCompare(String(b.unit), "zh"));

    const total = rows.length;
    const pageRows = rows.slice((page - 1) * pageSize, page * pageSize);
    const planTotal = rows.reduce((s, r) => s + (r.plan_count || 0), 0);
    const hiredTotal = rows.reduce((s, r) => s + (r.hired_count || 0), 0);
    const statusCount = { "已招满": 0, "部分招满": 0, "未招满": 0, "待公示": 0 };
    const eduCount = {};
    const units = new Set();
    rows.forEach((r) => {
      statusCount[r.fill_status] = (statusCount[r.fill_status] || 0) + 1;
      units.add(r.unit);
      const k = r.edu_level || "不限";
      eduCount[k] = (eduCount[k] || 0) + 1;
    });

    const F = R.facets || {};
    const facet = (field, list) => list.map((v) => ({
      value: v, count: base.filter((r) => (r[field] || "不限") === v).length,
    }));
    const majorCount = {};
    base.forEach((r) => (r.major_cat || "").split("/").filter(Boolean).forEach((c) => {
      majorCount[c] = (majorCount[c] || 0) + 1;
    }));
    const scope = D.scopes[city + "|" + year] ||
      { positions: 0, announcements: 0, hires: 0, claimed_total: 0, fetched_at: null };

    return {
      query: { city: city, year: year, province: province || null },
      total: total,
      page: page,
      page_size: pageSize,
      pages: Math.max(Math.ceil(total / pageSize), 1),
      rows: pageRows,
      stats: {
        positions: total,
        units: units.size,
        plan_total: planTotal,
        claimed_total: scope.claimed_total || 0,
        hired_total: hiredTotal,
        filled_positions: statusCount["已招满"] || 0,
        fill_rate: planTotal ? Math.round((hiredTotal / planTotal) * 10000) / 10000 : 0,
        position_fill_rate: total ? Math.round(((statusCount["已招满"] || 0) / total) * 10000) / 10000 : 0,
        status_breakdown: statusCount,
        edu_breakdown: eduCount,
        has_hire_notice: (scope.announcements || 0) > 0,
      },
      facets: {
        education: facet("edu_level", F.education || []),
        fresh: facet("fresh_policy", F.fresh || []),
        major: (F.major || []).map((v) => ({ value: v, count: majorCount[v] || 0 })),
        category: facet("category", F.category || []),
        status: facet("fill_status", F.status || []),
        origin: (F.origin || []).map((v) => ({
          value: v, count: base.filter((r) => (r.data_origin || "live") === v).length,
        })),
      },
      scope: scope,
      fetched_at: scope.fetched_at || null,
    };
  }

  function staticDetail(id) {
    const D = window.__DATA__;
    const p = D.positions.find((x) => x.id === id);
    if (!p) return Promise.reject(new Error("岗位不存在"));
    const anns = D.announcements[p.city + "|" + p.year] || [];
    const peers = D.positions.filter((x) => x.city === p.city && x.year === p.year && x.unit === p.unit)
      .slice(0, 20).map((x) => ({ id: x.id, name: x.name, code: x.code, plan_count: x.plan_count }));
    return Promise.resolve(Object.assign({}, p, { announcements: anns, unit_peers: peers }));
  }

  function staticApi(path, params) {
    const D = window.__DATA__;
    if (path === "/api/meta") return Promise.resolve(D.meta);
    if (path === "/api/search") return Promise.resolve(staticSearch(params || {}));
    if (path.indexOf("/api/positions/") === 0) {
      return staticDetail(Number(path.split("/").pop()));
    }
    if (path === "/api/jobs") return Promise.resolve({ jobs: [] });
    if (path === "/api/probe") {
      return Promise.resolve({ ok: false, results: [], error: "静态站点不支持连通性检测" });
    }
    return Promise.reject(new Error("静态预览站点不支持该接口"));
  }

  /* ---------------- 工具 ---------------- */
  function api(path, params) {
    if (STATIC) return staticApi(path, params);
    const qs = params ? "?" + new URLSearchParams(params).toString() : "";
    return fetch(path + qs).then((r) => {
      if (!r.ok) return r.json().then((e) => Promise.reject(new Error(e.error || r.statusText)));
      return r.json();
    });
  }

  function post(path, body) {
    if (STATIC) return Promise.reject(new Error("静态站点不支持在线采集"));
    return fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    }).then((r) => r.json().then((data) => {
      if (!r.ok) return Promise.reject(new Error(data.error || r.statusText));
      return data;
    }));
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function fmt(n) {
    return Number(n || 0).toLocaleString("zh-CN");
  }

  /* 源表里招聘人数常写 0（长期招聘/不限人数），展示为「若干」而不是 0 人 */
  function planText(n) {
    const v = Number(n || 0);
    return v > 0 ? `${fmt(v)} 人` : "若干";
  }

  function debounce(fn, ms) {
    let t;
    return function () {
      clearTimeout(t);
      const args = arguments;
      t = setTimeout(() => fn.apply(null, args), ms);
    };
  }

  let toastTimer;
  function toast(msg, kind) {
    const el = $("toast");
    el.textContent = msg;
    el.style.background = kind === "error" ? "#8f2f26" : "";
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function loading(on) {
    const bar = $("loadingBar");
    if (on) bar.classList.add("active");
    else {
      bar.classList.remove("active");
      bar.classList.add("done");
      setTimeout(() => bar.classList.remove("done"), 320);
    }
  }

  /* ---------------- 初始化 ---------------- */
  async function init() {
    try {
      if (STATIC) {
        const res = await fetch("data.json");
        window.__DATA__ = await res.json();
        state.meta = window.__DATA__.meta;
      } else {
        state.meta = await api("/api/meta");
      }
    } catch (e) {
      toast("元数据加载失败：" + e.message, "error");
      return;
    }
    const meta = state.meta;
    const cityMeta = meta.cities.find((c) => c.city === meta.defaults.city) || meta.cities[0];
    state.city = cityMeta ? cityMeta.city : meta.defaults.city;
    state.province = cityMeta ? cityMeta.province : "";
    state.year = cityMeta && cityMeta.years.length ? Math.max(...cityMeta.years) : meta.defaults.year;

    fillProvinceSelect();
    fillCitySelect();
    fillYearSelect();
    fillConditionSelects();
    bindEvents();
    await search();
    // 支持 #p=<id> 深链：刷新/分享后直接打开该岗位详情
    const deep = location.hash.match(/^#p=(\d+)$/);
    if (deep) openDrawer(Number(deep[1]));
  }

  function fillProvinceSelect() {
    const sel = $("selProvince");
    sel.innerHTML = state.meta.provinces
      .map((p) => `<option value="${esc(p.name)}">${esc(p.name)}</option>`)
      .join("");
    sel.value = state.province;
  }

  function fillCitySelect() {
    const sel = $("selCity");
    const prov = state.meta.provinces.find((p) => p.name === state.province);
    const cities = prov ? prov.cities : state.meta.cities;
    sel.innerHTML = cities
      .map((c) => `<option value="${esc(c.city)}">${esc(c.city)}</option>`)
      .join("");
    if (!cities.some((c) => c.city === state.city) && cities.length) state.city = cities[0].city;
    sel.value = state.city;
  }

  function fillYearSelect() {
    const sel = $("selYear");
    const cityMeta = state.meta.cities.find((c) => c.city === state.city);
    let years = cityMeta ? cityMeta.years.slice() : [];
    [2027, 2026, 2025, 2024].forEach((y) => { if (!years.includes(y)) years.push(y); });
    years.sort((a, b) => b - a);
    if (!years.includes(state.year)) state.year = years[0];
    sel.innerHTML = years.map((y) => `<option value="${y}">${y} 年</option>`).join("");
    sel.value = state.year;
  }

  function fillConditionSelects() {
    const R = RULES();
    const eduSel = $("selMyEdu");
    eduSel.innerHTML = (R.my_edu_options || [])
      .map((e) => `<option value="${esc(e)}">${esc(e)}</option>`).join("");
    eduSel.value = state.myEdu;

    const stSel = $("selMyStatus");
    stSel.innerHTML = (R.my_status_options || [])
      .map((s) => `<option value="${esc(s)}">${s === "非应届毕业生" ? "非应届 · 社会人员" : esc(s)}</option>`)
      .join("");
    stSel.value = state.myStatus;

    const sortSel = $("selSort");
    sortSel.innerHTML = (R.sort_options || [])
      .map((o) => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join("");
    sortSel.value = state.sort;
  }

  /* ---------------- 事件 ---------------- */
  function bindEvents() {
    $("selProvince").addEventListener("change", (e) => {
      state.province = e.target.value;
      fillCitySelect();
      fillYearSelect();
      state.page = 1;
      search();
    });
    $("selCity").addEventListener("change", (e) => {
      state.city = e.target.value;
      fillYearSelect();
      state.page = 1;
      search();
    });
    $("selYear").addEventListener("change", (e) => {
      state.year = Number(e.target.value);
      state.page = 1;
      search();
    });
    $("selMyEdu").addEventListener("change", (e) => {
      state.myEdu = e.target.value;
      state.page = 1;
      search();
    });
    $("selMyStatus").addEventListener("change", (e) => {
      state.myStatus = e.target.value;
      state.page = 1;
      search();
    });
    $("selSort").addEventListener("change", (e) => {
      state.sort = e.target.value;
      state.page = 1;
      search();
    });
    $("btnSearch").addEventListener("click", () => {
      state.keyword = $("inpKeyword").value.trim();
      state.page = 1;
      search();
    });
    $("inpKeyword").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        state.keyword = e.target.value.trim();
        state.page = 1;
        search();
      }
    });
    $("inpKeyword").addEventListener("input", debounce((e) => {
      state.keyword = e.target.value.trim();
      state.page = 1;
      search();
    }, 450));
    $("btnReset").addEventListener("click", () => {
      state.education = [];
      state.major = [];
      state.category = [];
      state.status = [];
      state.origin = [];
      state.keyword = "";
      $("inpKeyword").value = "";
      state.page = 1;
      search();
    });
    $("btnAbout").addEventListener("click", showAbout);
    $("btnExport").addEventListener("click", exportCsv);
    window.addEventListener("hashchange", () => {
      const m = location.hash.match(/^#p=(\d+)$/);
      if (m) openDrawer(Number(m[1]));
      else closeDrawer();
    });
    $("btnCollect").addEventListener("click", showCollect);
    $("dClose").addEventListener("click", closeDrawer);
    $("drawerMask").addEventListener("click", closeDrawer);
    $("mClose").addEventListener("click", closeModal);
    $("modalMask").addEventListener("click", (e) => {
      if (e.target === $("modalMask")) closeModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeDrawer();
        closeModal();
      }
    });
    $("tableBody").addEventListener("click", (e) => {
      const tr = e.target.closest("tr[data-id]");
      if (tr) openDrawer(Number(tr.dataset.id));
    });
    $("emptyState").addEventListener("click", (e) => {
      if (e.target.closest("[data-action=collect]")) showCollect();
    });
    $("facetPanel").addEventListener("click", (e) => {
      const item = e.target.closest(".facet-item");
      if (!item) return;
      const group = item.closest(".facet-group").dataset.facet;
      const value = item.dataset.value;
      const arr = state[group];
      const i = arr.indexOf(value);
      if (i >= 0) arr.splice(i, 1);
      else arr.push(value);
      state.page = 1;
      search();
    });
  }

  /* ---------------- 检索 ---------------- */
  function buildParams() {
    const params = {
      city: state.city,
      year: state.year,
      province: state.province,
      my_edu: state.myEdu,
      my_status: state.myStatus,
      sort: state.sort,
      page: state.page,
      page_size: state.pageSize,
    };
    if (state.keyword) params.keyword = state.keyword;
    if (state.education.length) params.education = state.education.join(",");
    if (state.major.length) params.major = state.major.join(",");
    if (state.category.length) params.category = state.category.join(",");
    if (state.status.length) params.status = state.status.join(",");
    if (state.origin.length) params.origin = state.origin.join(",");
    return params;
  }

  async function search() {
    loading(true);
    const params = buildParams();

    try {
      const data = await api("/api/search", params);
      state.last = data;
      render(data);
    } catch (e) {
      toast("检索失败：" + e.message, "error");
    } finally {
      loading(false);
    }
  }

  /* ---------------- 导出 CSV ---------------- */
  function csvCell(v) {
    const s = String(v == null ? "" : v);
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }

  function downloadCsv(text, name) {
    const blob = new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  }

  function exportCsv() {
    const params = buildParams();
    delete params.page;
    delete params.page_size;
    if (!STATIC) {
      window.location.href = "/api/export?" + new URLSearchParams(params).toString();
      return;
    }
    const cols = RULES().csv_columns || [];
    if (!cols.length) return toast("导出列未配置", "error");
    const res = staticSearch(Object.assign({}, params, { all: 1 }));
    const lines = [cols.map((c) => csvCell(c.label)).join(",")];
    res.rows.forEach((r) => lines.push(cols.map((c) => csvCell(r[c.key])).join(",")));
    downloadCsv(lines.join("\r\n"), `${params.city}${params.year}年岗位_${res.rows.length}条.csv`);
    toast(`已导出 ${res.rows.length} 条`);
  }

  function render(data) {
    const q = data.query;
    $("scopeTitle").textContent = `${q.year} 年 · ${q.province || ""}${q.city}市`;
    $("scopeSub").textContent = data.fetched_at
      ? `数据更新 ${data.fetched_at} · 库内 ${data.scope.positions} 个岗位`
      : "尚无本地数据，请先采集";
    $("metaFetched").textContent = data.fetched_at ? "缓存更新 " + data.fetched_at : "暂无缓存";

    renderStats(data.stats);
    renderFacets(data.facets);
    renderTable(data.rows);
    renderFoot(data);
    renderPagination(data);
    renderDemoBanner(data.rows);
    $("totalCount").textContent = fmt(data.total);
  }

  function renderFoot(data) {
    const hasDemo = data.rows.some((r) => r.data_origin === "demo");
    $("tableFoot").innerHTML = `
      <span>数据来源：<b>${esc(data.query.city)}市人力资源和社会保障局</b>官网公告及附件</span>
      <span>抓取 / 缓存时间：${esc(data.fetched_at || "—")}</span>
      <span>招满情况 = 拟聘人数 ÷ 招聘人数，点击行查看计算过程</span>
      ${hasDemo ? '<span style="color:var(--amber)">含演示数据</span>' : ""}`;
  }

  function renderStats(s) {
    const gap = Math.max(s.plan_total - s.hired_total, 0);
    const fillPct = Math.round((s.fill_rate || 0) * 1000) / 10;
    const posPct = Math.round((s.position_fill_rate || 0) * 1000) / 10;
    // 岗位表里人数常是公式且缓存为 0，公告正文的「共招 X 名」作为年度口径兜底展示
    const claimed = Number(s.claimed_total || 0);
    const claimHint = claimed > s.plan_total
      ? `<div class="stat-foot">公告称共招 <b>${fmt(claimed)}</b> 人${s.plan_total
        ? "（岗位表合计 " + fmt(s.plan_total) + " 人）" : "（岗位表未填人数）"}</div>`
      : "";
    $("stats").innerHTML = `
      <div class="stat">
        <div class="stat-label">符合条件的岗位</div>
        <div class="stat-value">${fmt(s.positions)}<small>个</small></div>
        <div class="stat-foot">覆盖 ${fmt(s.units)} 个招聘单位 · ${fmt(gap)} 个缺口名额</div>
      </div>
      <div class="stat">
        <div class="stat-label">招聘人数合计</div>
        <div class="stat-value">${fmt(s.plan_total)}<small>人</small></div>
        <div class="stat-foot">已拟聘 ${fmt(s.hired_total)} 人 · 缺口 <b style="color:${gap > 0 ? "var(--vermilion)" : "var(--ink-2)"}">${fmt(gap)}</b> 人</div>
        ${claimHint}
        <div class="bar"><i style="width:${Math.min(fillPct, 100)}%"></i></div>
      </div>
      <div class="stat">
        <div class="stat-label">已招满岗位</div>
        <div class="stat-value">${fmt(s.filled_positions)}<small>/ ${fmt(s.positions)}</small></div>
        <div class="stat-foot">岗位招满比例 ${posPct}%</div>
        <div class="bar"><i style="width:${Math.min(posPct, 100)}%"></i></div>
      </div>
      <div class="stat">
        <div class="stat-label">人数招满率</div>
        <div class="stat-value">${fillPct}<small>%</small></div>
        <div class="stat-foot">拟聘人数 ÷ 招聘人数（按公式计算）</div>
        <div class="bar"><i style="width:${Math.min(fillPct, 100)}%;background:var(--amber)"></i></div>
      </div>`;
  }

  function renderFacets(facets) {
    const map = {
      education: "facetEducation",
      major: "facetMajor",
      category: "facetCategory",
      status: "facetStatus",
      origin: "facetOrigin",
    };
    Object.keys(map).forEach((key) => {
      const list = facets[key] || [];
      const selected = state[key];
      $(map[key]).innerHTML = list.map((f) => {
        const label = key === "origin"
          ? (ORIGIN_LABEL[f.value] || f.value)
          : f.value;
        const checked = selected.includes(f.value);
        return `<div class="facet-item ${checked ? "checked" : ""}" data-value="${esc(f.value)}" 
                     style="${f.count === 0 ? "opacity:.45" : ""}">
          <input type="checkbox" ${checked ? "checked" : ""} tabindex="-1">
          <span>${esc(label)}</span>
          <span class="count">${fmt(f.count)}</span>
        </div>`;
      }).join("");
    });
  }

  function statusTag(status) {
    const cls = { "已招满": "tag-jade", "部分招满": "tag-amber", "未招满": "tag-vermilion", "待公示": "tag-slate" }[status] || "tag-outline";
    return `<span class="tag ${cls}">${esc(status)}</span>`;
  }

  function renderTable(rows) {
    const tb = $("tableBody");
    if (!rows.length) {
      tb.innerHTML = "";
      $("emptyState").style.display = "block";
      $("emptyState").innerHTML = `
        <div class="empty">
          <h3>暂无匹配的岗位数据</h3>
          <p>该城市 / 年度尚未采集，或当前筛选条件过窄。</p>
          <button class="btn btn-primary" data-action="collect">采集该城市数据</button>
        </div>`;
      $("tableBody").closest(".table-wrap").querySelector("table").style.display = "none";
      $("tableFoot").style.display = "none";
      return;
    }
    $("emptyState").style.display = "none";
    $("tableFoot").style.display = "";
    $("tableBody").closest(".table-wrap").querySelector("table").style.display = "";
    tb.innerHTML = rows.map((r) => {
      const pct = Math.min(Math.round((r.fill_rate || 0) * 100), 100);
      const fillClass = r.fill_status === "已招满" ? "full" : r.fill_status === "部分招满" ? "part" : r.fill_status === "未招满" ? "none" : "pending";
      const eduText = r.education || "不限";
      return `<tr data-id="${r.id}">
        <td>
          <div class="cell-unit">${esc(r.unit)}</div>
          <div class="cell-sub">${esc(r.dept || "")}</div>
        </td>
        <td>
          <div class="cell-post">${esc(r.name)}<span class="code">${esc(r.code || "—")}</span></div>
          <div class="cell-sub">${esc(CATEGORY_SHORT[r.category] || r.category || "")}${r.hire_mode ? " · " + esc(r.hire_mode) : ""}</div>
        </td>
        <td><span class="tag tag-outline">${esc(CATEGORY_SHORT[r.category] || r.category || "—")}</span></td>
        <td class="num">${planText(r.plan_count)}</td>
        <td class="fill-cell">
          <div class="fill-num"><b>${fmt(r.hired_count)}</b><span> / ${planText(r.plan_count)}</span></div>
          <div class="mini-bar"><i class="${fillClass}" style="width:${pct}%"></i></div>
          <div style="margin-top:3px">${statusTag(r.fill_status)}</div>
        </td>
        <td><span class="tag tag-outline">${esc(eduText)}</span></td>
        <td>
          <div class="cell-major">${esc(r.major_req || "专业不限")}</div>
          <div class="cell-sub">${esc((r.major_cat || "").replace(/\//g, " · "))}</div>
        </td>
        <td><span class="tag ${r.fresh_policy === "应届限定" ? "tag-amber" : "tag-slate"}">${esc(r.fresh_policy || "不限应届")}</span></td>
        <td class="num">${r.applied_count != null ? fmt(r.applied_count) : "—"}</td>
      </tr>`;
    }).join("");
  }

  function renderPagination(data) {
    const p = $("pagination");
    if (data.pages <= 1) {
      p.innerHTML = `<span>第 ${data.page} / ${data.pages} 页</span>`;
      return;
    }
    p.innerHTML = `
      <button class="btn btn-sm" ${data.page <= 1 ? "disabled" : ""} data-page="${data.page - 1}">上一页</button>
      <span>第 <b style="font-family:var(--mono);color:var(--ink)">${data.page}</b> / ${data.pages} 页</span>
      <button class="btn btn-sm" ${data.page >= data.pages ? "disabled" : ""} data-page="${data.page + 1}">下一页</button>`;
    p.querySelectorAll("[data-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.page = Number(btn.dataset.page);
        search();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });
  }

  function renderDemoBanner(rows) {
    const demoCount = rows.filter((r) => r.data_origin === "demo").length;
    const hasDemo = demoCount > 0;
    const el = $("demoBanner");
    el.style.display = hasDemo ? "inline-block" : "none";
    if (hasDemo) {
      el.textContent = `本页 ${demoCount} 条为演示数据（示例结构，非公告原文）· 点击了解`;
      el.style.cursor = "pointer";
      el.onclick = showAbout;
    }
  }

  /* ---------------- 详情抽屉 ---------------- */
  async function openDrawer(id) {
    if (location.hash !== "#p=" + id) history.replaceState(null, "", "#p=" + id);
    $("drawerMask").classList.add("open");
    $("drawer").classList.add("open");
    $("dTitle").textContent = "加载中…";
    $("dSub").textContent = "";
    $("dBody").innerHTML = "";
    try {
      const d = await api("/api/positions/" + id);
      renderDrawer(d);
    } catch (e) {
      $("dBody").innerHTML = `<p style="color:var(--vermilion)">加载失败：${esc(e.message)}</p>`;
    }
  }

  function closeDrawer() {
    if (/^#p=\d+$/.test(location.hash)) history.replaceState(null, "", location.pathname + location.search);
    $("drawerMask").classList.remove("open");
    $("drawer").classList.remove("open");
  }

  function renderDrawer(d) {
    $("dTitle").textContent = d.name;
    $("dSub").textContent = `${d.unit} · 岗位代码 ${d.code || "—"}`;

    const gap = Math.max((d.plan_count || 0) - (d.hired_count || 0), 0);
    const hasPlan = Number(d.plan_count || 0) > 0;
    const pct = Math.round((d.fill_rate || 0) * 1000) / 10;
    const gapColor = d.fill_status === "已招满" ? "var(--jade)" : d.fill_status === "部分招满" ? "var(--amber)" : d.fill_status === "未招满" ? "var(--vermilion)" : "var(--muted)";

    const hires = (d.hire_records || []).map((h) => `
      <div class="hire-item">
        <span class="person">${esc(h.person || "—")}</span>
        <span class="cell-sub">${esc(h.batch || "")}</span>
        <span class="meta">${esc(h.published_at || "")}</span>
      </div>`).join("");

    const anns = (d.announcements || []).map((a) => `
      <div class="ann-item">
        <a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a>
        <div class="meta">
          <span>${a.kind === "recruit" ? "招聘公告" : a.kind === "hire_notice" ? "拟聘用公示" : "其他公告"}</span>
          <span>${esc(a.published_at || "")}</span>
          <span class="tag ${a.data_origin === "live" ? "tag-jade" : "tag-amber"}">${a.data_origin === "live" ? "正式采集" : "演示"}</span>
          <span>抓取 ${esc(a.fetched_at || "")}</span>
        </div>
      </div>`).join("") || `<p style="color:var(--muted);font-size:12px">暂无关联公告记录</p>`;

    const peers = (d.unit_peers || [])
      .filter((p) => p.id !== d.id)
      .map((p) => `<span class="peer" data-peer="${p.id}">${esc(p.name)} · ${planText(p.plan_count)}</span>`).join("");

    $("dBody").innerHTML = `
      <div class="section">
        <div class="section-title"><span>招满情况</span>${statusTag(d.fill_status)}</div>
        <div class="formula">
          <div class="formula-row"><span class="lbl">招聘计划</span><span class="val">${planText(d.plan_count)}</span></div>
          <div class="formula-row"><span class="lbl">实际拟聘</span><span class="val">${fmt(d.hired_count)} 人</span></div>
          <div class="formula-rule"></div>
          <div class="formula-result">
            <span class="lbl">缺口</span>
            <span class="gap" style="color:${gapColor}">${hasPlan ? fmt(gap) + " 人" : "—"}</span>
            <span style="margin-left:auto;font-size:12px;color:var(--muted)">招满率 <b style="font-family:var(--mono);color:var(--ink)">${hasPlan ? pct + "%" : "—"}</b></span>
          </div>
          <div class="formula-note">
            ${hasPlan
              ? `计算式：${fmt(d.plan_count)} − ${fmt(d.hired_count)} = ${fmt(gap)}`
              : "该岗位源的「招聘人数」为 0（长期招聘或未公布），缺口与招满率无法计算；已招满/部分招满等状态仍按实际拟聘人数判定。"}
            ${d.applied_count != null ? `；报名 ${fmt(d.applied_count)} 人，竞争比 ${d.competition_ratio || "—"} : 1` : ""}
            <br>
            拟聘人数取自该市人社局发布的《拟聘用人员名单公示》，按「单位 + 岗位代码」匹配。
            ${d.fill_status === "待公示" ? "该单位本年度尚未检索到拟聘用公示，暂无法判定是否招满。" : ""}
            ${d.fill_status === "未招满" ? "已发布拟聘用公示，但未匹配到该岗位的拟聘人员，可能为岗位取消或无人录用。" : ""}
          </div>
        </div>
      </div>

      <div class="section">
        <div class="section-title"><span>岗位与报考条件</span><span class="tag tag-outline">${esc(d.category || "")}</span></div>
        <dl class="kv">
          <dt>招聘单位</dt><dd>${esc(d.unit)}</dd>
          <dt>主管部门</dt><dd>${esc(d.dept || "—")}</dd>
          <dt>岗位描述</dt><dd>${esc(d.description || "—")}</dd>
          <dt>学历要求</dt><dd>${esc(d.education || "不限")}${d.degree && d.degree !== "不限" ? `（${esc(d.degree)}）` : ""}</dd>
          <dt>专业要求</dt><dd>${esc(d.major_req || "专业不限")}<br><span style="color:var(--muted);font-size:12px">归类：${esc((d.major_cat || "").replace(/\//g, " / "))}</span></dd>
          <dt>身份要求</dt><dd>${esc(d.fresh_policy || "不限应届")}</dd>
          <dt>户籍要求</dt><dd>${esc(d.hukou_limit || "不限")}</dd>
          <dt>其他条件</dt><dd>${esc(d.other_req || "—")}</dd>
          <dt>考试方式</dt><dd>${esc(d.exam_type || "—")}</dd>
          <dt>经费来源</dt><dd>${esc(d.funding || "—")}${d.hire_mode ? " · " + esc(d.hire_mode) : ""}</dd>
        </dl>
      </div>

      <div class="section">
        <div class="section-title"><span>拟聘人员</span><span>${(d.hire_records || []).length} 人</span></div>
        ${hires ? `<div class="hire-list">${hires}</div>` : `<p style="color:var(--muted);font-size:12px">暂无该岗位的拟聘记录${d.fill_status === "待公示" ? "（拟聘用公示尚未发布）" : ""}</p>`}
      </div>

      ${peers ? `<div class="section">
        <div class="section-title"><span>同单位其他岗位</span></div>
        <div class="peer-list">${peers}</div>
      </div>` : ""}

      <div class="section">
        <div class="section-title"><span>数据来源</span><span>${esc(d.fetched_at || "")}</span></div>
        <div class="ann-list">${anns}</div>
        <p style="font-size:11px;color:var(--muted);margin-top:10px;line-height:1.7">
          来源网站：${esc((d.announcements && d.announcements[0] && d.announcements[0].source_name) || d.city + "市人力资源和社会保障局")}；
          原始页面已缓存至本地，重复查询不再重复抓取。
        </p>
      </div>`;

    $("dBody").querySelectorAll("[data-peer]").forEach((el) => {
      el.addEventListener("click", () => openDrawer(Number(el.dataset.peer)));
    });
    $("dBody").scrollTop = 0;
  }

  /* ---------------- 弹窗 ---------------- */
  function openModal(title, html) {
    $("mTitle").textContent = title;
    $("mBody").innerHTML = html;
    $("modalMask").classList.add("open");
  }

  function closeModal() {
    $("modalMask").classList.remove("open");
  }

  function showAbout() {
    openModal("数据说明与计算口径", `
      <h4>数据从哪里来</h4>
      <p>岗位与拟聘信息来自各设区市人力资源和社会保障局官网发布的《事业单位公开招聘工作人员公告》及其附件岗位表（xlsx）、《拟聘用人员名单公示》。系统按城市维护数据源（人社局官网栏目页），抓取后原文与附件缓存到本地，第二次检索直接读缓存。</p>
      <h4>招满情况怎么算</h4>
      <ul>
        <li><code>缺口 = 招聘人数 − 实际拟聘人数</code></li>
        <li><code>招满率 = 实际拟聘人数 ÷ 招聘人数</code></li>
        <li>已招满：拟聘人数 ≥ 招聘人数；部分招满：0 &lt; 拟聘 &lt; 招聘；未招满：该单位已发布拟聘用公示但该岗位无拟聘人员；待公示：该单位本年度尚未检索到拟聘用公示。</li>
        <li>拟聘记录按「招聘单位 + 岗位代码」匹配，岗位代码缺失时退化为「单位 + 岗位名称」。</li>
      </ul>
      <h4>数据标识</h4>
      <ul>
        <li><b>正式采集</b>：从政府官网抓取并解析的真实公告数据，附原文链接与抓取时间。</li>
        <li>平台不再内置任何演示数据：某个城市没有结果，就是该城市还没采集到真实公告，点「采集 / 刷新」可以尝试抓取。</li>
      </ul>
      <h4>筛选口径</h4>
      <p>「我的学历 / 我的身份」采用“可报”口径：选择本科会同时包含要求大专及以下的岗位；非应届身份包含「不限应届」与「仅社会人员」的岗位。专业大类由专业要求原文按关键词归一化，仅为辅助筛选，最终以公告原文为准。</p>
      <p style="color:var(--muted);font-size:12px;margin-top:14px">提示：政务网站存在访问频率限制，采集时请勿频繁刷新；本平台不存储考生个人敏感信息，姓名已脱敏。</p>
    `);
  }

  function showCollect() {
    if (STATIC) {
      openModal("关于在线采集", `
        <p style="margin-top:0">当前访问的是<strong>静态预览站点</strong>：页面与数据是一次性导出的快照，任何人在此站点上都只能检索现有数据，不会触发对政府网站的实时抓取。</p>
        <p>实时采集需要一个可运行 Python 的服务器环境。在项目目录执行 <code>python3 server.py</code> 后，本地打开 <code>http://localhost:8000</code>，点击「采集 / 刷新」即可抓取指定城市、年度的最新公告与岗位表，并自动缓存。</p>
        <p style="color:var(--muted);font-size:12px;margin-bottom:0">站点内只有真实采集数据：南京 2027 的 313 个岗位（及其公告原文链接）。其余城市尚未采集，因此没有结果。</p>
      `);
      return;
    }
    const cityOptions = Array.from(new Set(state.meta.sources.map((s) => s.city)))
      .map((c) => `<option value="${esc(c)}" ${c === state.city ? "selected" : ""}>${esc(c)}</option>`).join("");
    const years = [2026, 2025, 2024, 2023].map((y) => `<option value="${y}" ${y === state.year ? "selected" : ""}>${y} 年</option>`).join("");
    openModal("采集 / 刷新数据", `
      <p style="margin-top:0;color:var(--muted);font-size:12px">从市政府人社部门官网抓取指定城市、年度的招聘公告与岗位表；已抓取过的页面默认命中本地缓存，勾选“强制刷新”可重新请求。</p>
      <div class="form-row">
        <div class="field"><label>城市</label><select class="select" id="cCity">${cityOptions}</select></div>
        <div class="field"><label>年度</label><select class="select" id="cYear">${years}</select></div>
        <label style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--ink-2)">
          <input type="checkbox" id="cForce" style="accent-color:var(--jade)"> 强制刷新
        </label>
        <button class="btn" id="cProbe">连通性检测</button>
        <button class="btn btn-primary" id="cStart">开始采集</button>
      </div>
      <div class="collect-log" id="cLog"></div>
      <div id="cHistory" style="margin-top:14px"></div>
      <p style="font-size:11px;color:var(--muted);margin-bottom:0">支持自动解析 xlsx 岗位表与拟聘用名单；若附件为 pdf/doc，会保留原文链接并提示需人工确认，不会生成虚假数据。</p>
    `);

    api("/api/jobs").then((r) => {
      if (!r.jobs || !r.jobs.length) return;
      const rows = r.jobs.map((j) => {
        const s = j.stats || {};
        const cls = j.status === "success" ? "tag-jade" : j.status === "partial" ? "tag-amber" : "tag-vermilion";
        const label = { success: "成功", partial: "部分成功", failed: "失败", running: "进行中" }[j.status] || j.status;
        return `<div class="ann-item" style="display:flex;align-items:center;gap:10px">
          <span class="tag ${cls}">${label}</span>
          <span>${esc(j.city)} ${j.year}</span>
          <span style="color:var(--muted);font-size:11px">岗位 ${s.positions || 0} · 拟聘 ${s.hires || 0}</span>
          <span style="margin-left:auto;color:var(--muted);font-size:11px">${esc(j.started_at || "")}</span>
        </div>`;
      }).join("");
      $("cHistory").innerHTML = `<h4 style="font-size:11px;letter-spacing:.1em;color:var(--muted);margin:0 0 8px">最近采集任务</h4>${rows}`;
    }).catch(() => {});

    const log = $("cLog");
    const append = (text, cls) => {
      log.innerHTML += `<div class="${cls || ""}">${esc(text)}</div>`;
      log.scrollTop = log.scrollHeight;
    };

    $("cProbe").addEventListener("click", async () => {
      const city = $("cCity").value;
      append(`→ 检测 ${city} 数据源连通性…`);
      try {
        const r = await api("/api/probe", { city });
        r.results.forEach((x) => append(
          `${x.ok ? "✓" : "✗"} ${x.url} ${x.ok ? `HTTP ${x.status} · ${x.bytes} bytes` : (x.error || "")}`,
          x.ok ? "log-ok" : "log-err"));
      } catch (e) {
        append("检测失败：" + e.message, "log-err");
      }
    });

    $("cStart").addEventListener("click", async () => {
      const city = $("cCity").value;
      const year = Number($("cYear").value);
      const force = $("cForce").checked;
      $("cStart").disabled = true;
      $("cStart").textContent = "采集中…";
      append(`→ 开始采集 ${city} ${year} 年${force ? "（强制刷新）" : ""}`, "log-ok");
      try {
        const r = await post("/api/collect", { city, year, force });
        append(`结果：${r.status || (r.ok ? "success" : "failed")} · 岗位 ${r.stats ? r.stats.positions : 0} · 拟聘 ${r.stats ? r.stats.hires : 0}`, r.ok ? "log-ok" : "log-err");
        (r.log || []).forEach((line) => append("  " + line));
        if (r.error) append("错误：" + r.error, "log-err");
        state.meta = await api("/api/meta");
        state.city = city;
        state.year = year;
        state.province = (state.meta.cities.find((c) => c.city === city) || {}).province || state.province;
        fillProvinceSelect();
        fillCitySelect();
        fillYearSelect();
        state.page = 1;
        await search();
        toast(r.ok ? "采集完成，已更新数据" : "采集未获得结构化数据，详见日志", r.ok ? "" : "error");
      } catch (e) {
        append("采集失败：" + e.message, "log-err");
        toast("采集失败：" + e.message, "error");
      } finally {
        $("cStart").disabled = false;
        $("cStart").textContent = "开始采集";
      }
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
