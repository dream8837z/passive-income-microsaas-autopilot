"""Four browser apps that keep data on the device (Clutch, PropYield, DiviFlow, PD-POD Studio). M-09 DS markup."""
from __future__ import annotations

import json
from typing import Any

from .config import SiteConfig
from .public_domain_db import PUBLIC_DOMAIN_CATALOG
from .pseo_pages import fx_note, is_live
from .templates import ICON_OK, ICON_WARN, base_path, render_page


def RELATED_APPS(bp: str, rel: str) -> list[tuple[str, str]]:
    items = [("Savings interest calculator", f"{bp}/hysa/"), ("Dividend income calculator", f"{bp}/dividend/"),
             ("Rental vs NNN lease pages", f"{bp}/property/"), ("All browser apps", f"{bp}/apps/")]
    return items[1:] if "passive-income" in rel else items[:3]


def build_clutch_app(cfg: SiteConfig, market: dict[str, Any]) -> tuple[str, str]:
    rel = "apps/clutch-driving-instructor.html"
    title = "Clutch driving instructor lesson manager"
    desc = (
        "Free browser app for independent driving instructors: track learners, book lessons, tick off skills, "
        "log fees and print progress reports. Data stays on your device."
    )
    body = f"""
    <header class="page-head">
      <h1>Track learners and lessons as a driving instructor</h1>
      <p class="lead">Add learners, book lessons, tick off skills and see fees in one place. Everything is saved in this browser; export a backup file to move it to another device.</p>
    </header>
    <div class="grid-2 sec">
      <section class="panel no-print" aria-labelledby="add-t">
        <h2 id="add-t">Add a learner</h2>
        <form id="studentForm" class="app-form">
          <div class="field"><label for="sName">Full name</label><input id="sName" required maxlength="80" autocomplete="off" placeholder="e.g. Alex Carter"></div>
          <div class="field"><label for="sPhone">Phone</label><input id="sPhone" maxlength="40" autocomplete="off" inputmode="tel" placeholder="e.g. +1 555-0192"></div>
          <div class="field"><label for="sRate">Hourly rate (USD)</label><input id="sRate" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="65"></div>
          <div class="field"><label for="sTestDate">Driving test date</label><input id="sTestDate" type="date"></div>
          <div><button class="btn btn-primary" type="submit">Add learner</button></div>
        </form>
      </section>

      <section class="panel no-print" aria-labelledby="book-t">
        <h2 id="book-t">Book a lesson</h2>
        <form id="lessonForm" class="app-form">
          <div class="field"><label for="lStudent">Learner</label><select id="lStudent" required></select></div>
          <div class="field"><label for="lDateTime">Date and time</label><input id="lDateTime" type="datetime-local" required></div>
          <div class="field"><label for="lHours">Length (hours)</label><input id="lHours" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="2"></div>
          <div class="field"><label for="lTopic">Focus</label><input id="lTopic" maxlength="120" autocomplete="off" placeholder="e.g. Parallel parking"></div>
          <div><button class="btn btn-secondary" type="submit">Book lesson</button></div>
        </form>
      </section>
    </div>

    <div class="kpi-grid sec" role="list">
      <div class="kpi" role="listitem"><span class="kpi-label">Learners</span><span class="kpi-val" id="kpiStudents">0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Lessons booked</span><span class="kpi-val" id="kpiLessons">0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Average test readiness</span><span class="kpi-val" id="kpiReady">0%</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Lesson fees logged</span><span class="kpi-val" id="kpiRev">$0</span></div>
    </div>

    <section class="sec" aria-labelledby="lr-t">
      <h2 id="lr-t">Learners and skills</h2>
      <p class="muted">Press a skill to mark it learned. Readiness updates as you go.</p>
      <div id="studentList"></div>
    </section>

    <section class="sec" aria-labelledby="ls-t">
      <h2 id="ls-t">Booked lessons</h2>
      <div class="table-wrap" tabindex="0" role="region" aria-label="Booked lessons">
        <table>
          <caption>Lessons in date order</caption>
          <thead><tr><th scope="col">Date and time</th><th scope="col">Learner</th><th scope="col">Hours</th><th scope="col">Focus</th><th scope="col" class="num">Fee</th><th scope="col" class="no-print">Action</th></tr></thead>
          <tbody id="lessonTable"></tbody>
        </table>
      </div>
    </section>

    <section class="sec no-print" aria-labelledby="bk-t">
      <h2 id="bk-t">Backup and print</h2>
      <div class="actions">
        <button class="btn btn-secondary" type="button" id="clutchExport">Export backup (JSON)</button>
        <button class="btn btn-secondary" type="button" id="clutchImport">Import backup</button>
        <input id="importFile" class="hidden-input" type="file" accept=".json,application/json" aria-label="Backup file">
        <button class="btn btn-secondary" type="button" id="clutchPrint">Print progress report</button>
        <button class="btn btn-secondary" type="button" id="clutchDemo">Load example learners</button>
      </div>
      <p id="clutchStatus" class="status" role="status" aria-live="polite"></p>
    </section>

    <section class="sec prose" aria-labelledby="faq-t">
      <h2 id="faq-t">Questions instructors ask</h2>
      <h3>Is there a monthly fee?</h3>
      <p>No. Clutch runs in your browser and saves to local storage, so there is no account and no server.</p>
      <h3>How do I move my learners to another phone or laptop?</h3>
      <p>Press Export backup, then open Clutch on the other device and use Import backup with that file.</p>
    </section>

    <script>
    (function() {{
    "use strict";
    // M-04: every value is written with textContent / DOM nodes (no innerHTML with user data),
    // and both localStorage and imported backups pass the same schema check before use.
    const SKILLS = ["Controls", "City Traffic", "Parallel Park", "Highway", "Mock Test"];
    const STORAGE_KEY = "wealthstack_clutch_v1";
    const LIMITS = {{ students: 500, lessons: 5000, name: 80, phone: 40, date: 20, topic: 120 }};
    const ID_RE = /^[A-Za-z0-9_-]{{1,40}}$/;

    function defaultState() {{
      return {{
        students: [
          {{ id: "st1", name: "Maya Lin", phone: "555-0148", rate: 65, testDate: "2027-01-18", skills: [true, true, true, false, false] }},
          {{ id: "st2", name: "Daniel Brooks", phone: "555-0194", rate: 70, testDate: "2027-02-05", skills: [true, true, true, true, false] }},
          {{ id: "st3", name: "Sofia Patel", phone: "555-0123", rate: 65, testDate: "2027-02-22", skills: [true, false, false, false, false] }}
        ],
        lessons: [
          {{ id: "ls1", studentId: "st1", dt: "2026-11-24T10:00", hours: 2, topic: "Parallel parking & hill starts", fee: 130 }},
          {{ id: "ls2", studentId: "st2", dt: "2026-11-25T14:30", hours: 1.5, topic: "Full 45-min mock exam route", fee: 105 }}
        ]
      }};
    }}

    function str(v, max) {{ return typeof v === "string" && v.length <= max; }}
    function num(v, lo, hi) {{ return typeof v === "number" && isFinite(v) && v >= lo && v <= hi; }}

    // Returns a clean copy (only known keys) or null when anything is off.
    function validateState(raw) {{
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
      if (!Array.isArray(raw.students) || !Array.isArray(raw.lessons)) return null;
      if (raw.students.length > LIMITS.students || raw.lessons.length > LIMITS.lessons) return null;
      const students = [];
      const ids = new Set();
      for (const s of raw.students) {{
        if (!s || typeof s !== "object") return null;
        if (!str(s.id, 40) || !ID_RE.test(s.id) || ids.has(s.id)) return null;
        if (!str(s.name, LIMITS.name) || !s.name.trim()) return null;
        if (!str(s.phone, LIMITS.phone) || !str(s.testDate, LIMITS.date)) return null;
        if (!num(s.rate, 0, 10000)) return null;
        if (!Array.isArray(s.skills) || s.skills.length !== SKILLS.length || !s.skills.every(b => typeof b === "boolean")) return null;
        ids.add(s.id);
        students.push({{ id: s.id, name: s.name, phone: s.phone, rate: s.rate, testDate: s.testDate, skills: s.skills.slice() }});
      }}
      const lessons = [];
      for (const l of raw.lessons) {{
        if (!l || typeof l !== "object") return null;
        if (!str(l.id, 40) || !ID_RE.test(l.id) || !ids.has(l.studentId)) return null;
        if (!str(l.dt, LIMITS.date) || !str(l.topic, LIMITS.topic)) return null;
        if (!num(l.hours, 0, 24) || !num(l.fee, 0, 1000000)) return null;
        lessons.push({{ id: l.id, studentId: l.studentId, dt: l.dt, hours: l.hours, topic: l.topic, fee: l.fee }});
      }}
      return {{ students, lessons }};
    }}

    let state = (() => {{
      try {{
        const raw = localStorage.getItem(STORAGE_KEY);
        if (raw) {{
          const ok = validateState(JSON.parse(raw));
          if (ok) return ok;
        }}
      }} catch (e) {{}}
      return defaultState();
    }})();

    function setStatus(msg) {{ document.getElementById("clutchStatus").textContent = msg; }}

    function save() {{
      try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); }} catch (e) {{}}
      render();
    }}

    function el(tag, attrs, text) {{
      const node = document.createElement(tag);
      if (attrs) for (const k of Object.keys(attrs)) node.setAttribute(k, attrs[k]);
      if (text !== undefined) node.textContent = text;
      return node;
    }}

    function addStudent(e) {{
      e.preventDefault();
      const name = document.getElementById("sName").value.trim().slice(0, LIMITS.name);
      if (!name) return;
      state.students.push({{
        id: "st" + Date.now(),
        name,
        phone: document.getElementById("sPhone").value.trim().slice(0, LIMITS.phone),
        rate: Math.min(Math.max(Number(document.getElementById("sRate").value) || 65, 0), 10000),
        testDate: (document.getElementById("sTestDate").value || "TBD").slice(0, LIMITS.date),
        skills: [false, false, false, false, false]
      }});
      e.target.reset();
      document.getElementById("sRate").value = 65;
      save();
    }}

    function toggleSkill(sid, idx) {{
      const s = state.students.find(x => x.id === sid);
      if (!s) return;
      s.skills[idx] = !s.skills[idx];
      save();
    }}

    function removeStudent(sid) {{
      state.students = state.students.filter(x => x.id !== sid);
      state.lessons = state.lessons.filter(x => x.studentId !== sid);
      save();
    }}

    function bookLesson(e) {{
      e.preventDefault();
      const sid = document.getElementById("lStudent").value;
      const st = state.students.find(x => x.id === sid);
      if (!st) return;
      const hours = Math.min(Math.max(Number(document.getElementById("lHours").value) || 1, 0), 24);
      state.lessons.push({{
        id: "ls" + Date.now(),
        studentId: sid,
        dt: document.getElementById("lDateTime").value.slice(0, LIMITS.date),
        hours,
        topic: (document.getElementById("lTopic").value.trim() || "General driving practice").slice(0, LIMITS.topic),
        fee: Math.round(hours * st.rate * 100) / 100
      }});
      e.target.reset();
      document.getElementById("lHours").value = 2;
      save();
    }}

    function removeLesson(lid) {{
      state.lessons = state.lessons.filter(x => x.id !== lid);
      save();
    }}

    function exportClutchJSON() {{
      const blob = new Blob([JSON.stringify(state, null, 2)], {{ type: "application/json" }});
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "clutch-instructor-backup.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }}

    function importClutchText(text) {{
      let parsed;
      try {{ parsed = JSON.parse(text); }} catch (err) {{ parsed = null; }}
      const clean = validateState(parsed);
      if (!clean) {{
        setStatus("Import failed: this file is not a Clutch backup. Export a backup from Clutch and try again.");
        return false;
      }}
      state = clean;
      save();
      setStatus("Done: imported " + clean.students.length + " learners and " + clean.lessons.length + " lessons.");
      return true;
    }}

    function importClutchJSON(e) {{
      const file = e.target.files[0];
      if (!file) return;
      if (file.size > 2000000) {{ setStatus("Import failed: the file is larger than 2 MB."); return; }}
      const reader = new FileReader();
      reader.onload = () => importClutchText(String(reader.result));
      reader.readAsText(file);
      e.target.value = "";
    }}

    function resetDemoData() {{
      state = defaultState();
      save();
    }}

    function render() {{
      const sel = document.getElementById("lStudent");
      sel.replaceChildren(...state.students.map(s => el("option", {{ value: s.id }}, s.name + " ($" + s.rate + "/hr)")));

      const totalReady = state.students.length
        ? Math.round(state.students.reduce((acc, s) => acc + (s.skills.filter(Boolean).length / SKILLS.length) * 100, 0) / state.students.length)
        : 0;
      const totalRev = state.lessons.reduce((acc, l) => acc + Number(l.fee || 0), 0);

      document.getElementById("kpiStudents").textContent = state.students.length;
      document.getElementById("kpiLessons").textContent = state.lessons.length;
      document.getElementById("kpiReady").textContent = totalReady + "%";
      document.getElementById("kpiRev").textContent = "$" + totalRev.toLocaleString();

      const list = document.getElementById("studentList");
      if (!state.students.length) {{
        list.replaceChildren(el("p", {{ class: "muted" }}, "No learners yet. Add your first learner above."));
      }} else {{
        list.replaceChildren(...state.students.map(s => {{
          const pct = Math.round((s.skills.filter(Boolean).length / SKILLS.length) * 100);
          const box = el("div", {{ class: "learner" }});
          const top = el("div", {{ class: "learner__top" }});
          const who = el("div");
          who.append(el("strong", null, s.name), " ",
            el("span", {{ class: "learner__meta" }}, (s.phone || "No phone") + " · $" + s.rate + " an hour · Test: " + s.testDate));
          const right = el("div");
          const rm = el("button", {{ type: "button", class: "btn btn-danger no-print" }}, "Remove");
          rm.addEventListener("click", () => removeStudent(s.id));
          right.append(el("span", {{ class: "learner__meta" }}, "Ready: " + pct + "% "), rm);
          top.append(who, right);
          const skills = el("div", {{ class: "chips" }});
          SKILLS.forEach((label, i) => {{
            const b = el("button", {{ type: "button", class: "chip", "aria-pressed": String(s.skills[i]) }},
              (s.skills[i] ? "Learned: " : "") + label);
            b.addEventListener("click", () => toggleSkill(s.id, i));
            skills.append(b);
          }});
          box.append(top, skills);
          return box;
        }}));
      }}

      const tbody = document.getElementById("lessonTable");
      const sorted = [...state.lessons].sort((a, b) => (a.dt || "").localeCompare(b.dt || ""));
      if (!sorted.length) {{
        const tr = el("tr");
        tr.append(el("td", {{ colspan: "6", class: "muted" }}, "No lessons scheduled yet."));
        tbody.replaceChildren(tr);
      }} else {{
        tbody.replaceChildren(...sorted.map(l => {{
          const st = state.students.find(x => x.id === l.studentId);
          const tr = el("tr");
          const del = el("button", {{ type: "button", class: "btn btn-danger" }}, "Delete");
          del.addEventListener("click", () => removeLesson(l.id));
          const act = el("td", {{ class: "no-print" }});
          act.append(del);
          tr.append(el("td", null, (l.dt || "").replace("T", " ")), el("td", null, st ? st.name : "Unknown"),
            el("td", null, l.hours + "h"), el("td", null, l.topic), el("td", {{ class: "num" }}, "$" + Number(l.fee).toLocaleString()), act);
          return tr;
        }}));
      }}
    }}

    document.getElementById("studentForm").addEventListener("submit", addStudent);
    document.getElementById("lessonForm").addEventListener("submit", bookLesson);
    document.getElementById("clutchExport").addEventListener("click", exportClutchJSON);
    document.getElementById("clutchImport").addEventListener("click", () => document.getElementById("importFile").click());
    document.getElementById("importFile").addEventListener("change", importClutchJSON);
    document.getElementById("clutchPrint").addEventListener("click", () => window.print());
    document.getElementById("clutchDemo").addEventListener("click", resetDemoData);
    render();
    }})();
    </script>
    """
    bp = base_path(cfg)
    return rel, render_page(cfg, rel, title, desc, body, kind="app", app={"name": "Clutch Driving Instructor Manager", "category": "BusinessApplication"},
                            related=RELATED_APPS(bp, rel))


def build_property_app(cfg: SiteConfig, market: dict[str, Any]) -> tuple[str, str]:
    rel = "apps/commercial-nnn-analyzer.html"
    icon_ok, icon_warn = ICON_OK, ICON_WARN
    title = "PropYield rental vs NNN lease cash flow tool"
    desc = (
        "Compare a mortgaged rental (mortgage, upkeep and management) with a triple-net (NNN) lease bought outright, "
        "and see both values after the years you choose. Before income tax."
    )
    body = f"""
    <header class="page-head">
      <h1>Compare a mortgaged rental with a triple-net lease</h1>
      <p class="lead">Enter the price, loan and rent for each option. A rental with a mortgage often loses money each month once upkeep and management are paid; a triple-net (NNN) tenant pays those costs instead. Results are before income tax.</p>
    </header>
    <div class="grid-2">
      <section class="panel" aria-labelledby="res-in">
        <h2 id="res-in">Rental with a mortgage</h2>
        <div class="app-form">
          <div class="field"><label for="pPrice">Price (USD)</label><input id="pPrice" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="370000" oninput="calcProp()"></div>
          <div class="field"><label for="pDown">Down payment (%)</label><input id="pDown" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="20" oninput="calcProp()"></div>
          <div class="field"><label for="pRate">30-year mortgage rate (%)</label><input id="pRate" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="7.0" oninput="calcProp()"></div>
          <div class="field"><label for="pRent">Rent per month (USD)</label><input id="pRent" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="2289" oninput="calcProp()"></div>
          <div class="field"><label for="pMaint">Upkeep per year (% of price)</label><input id="pMaint" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="1.0" oninput="calcProp()"></div>
          <div class="field"><label for="pMgmt">Management (% of rent)</label><input id="pMgmt" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="8.0" oninput="calcProp()"></div>
        </div>
      </section>
      <section class="panel" aria-labelledby="nnn-in">
        <h2 id="nnn-in">NNN lease bought with cash</h2>
        <div class="app-form">
          <div class="field"><label for="cPrice">Price (USD)</label><input id="cPrice" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="200000" oninput="calcProp()"></div>
          <div class="field"><label for="cRent">Rent per month (USD, tenant pays upkeep)</label><input id="cRent" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="1850" oninput="calcProp()"></div>
          <div class="field"><label for="pApprec">Value growth per year (%)</label><input id="pApprec" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="4.5" oninput="calcProp()"></div>
          <div class="field"><label for="pYears">Years held</label><input id="pYears" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="10" oninput="calcProp()"></div>
        </div>
      </section>
    </div>
    <div id="propAlert" class="note" role="status"></div>
    <div class="kpi-grid" role="list">
      <div class="kpi" role="listitem"><span class="kpi-label">Mortgage per month</span><span class="kpi-val" id="oMort">$0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Rental net per month</span><span class="kpi-val" id="oResNet">$0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">NNN net per month</span><span class="kpi-val" id="oCommNet">$0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">NNN cap rate</span><span class="kpi-val" id="oCap">0%</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Rental value later</span><span class="kpi-val" id="oResVal">$0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">NNN value later</span><span class="kpi-val" id="oCommVal">$0</span></div>
    </div>
    <section class="sec" aria-labelledby="sbs-t">
      <h2 id="sbs-t">Side by side</h2>
      <div class="table-wrap" tabindex="0" role="region" aria-label="Side by side">
        <table>
          <caption>Rental vs NNN lease</caption>
          <thead><tr><th scope="col">Item</th><th scope="col" class="num">Rental</th><th scope="col" class="num">NNN lease</th></tr></thead>
          <tbody id="propTable"></tbody>
        </table>
      </div>
      <div class="actions no-print"><button class="btn btn-secondary" type="button" onclick="window.print()">Print this comparison</button></div>
    </section>
    <p class="source-note">Default values are example assumptions: a 7.0% mortgage, rent of $2,289 a month and 4.5% yearly growth. Vacancies, insurance and income tax are not included.</p>

    <script>
    function fmt(n) {{
      const sign = n < 0 ? "-" : "";
      return sign + "$" + Math.abs(Math.round(n)).toLocaleString();
    }}
    function val(id) {{ return Number(String(document.getElementById(id).value).replace(/[^0-9.]/g, "")) || 0; }}
    function calcProp() {{
      const price = val("pPrice");
      const downPct = val("pDown");
      const rate = val("pRate");
      const rent = val("pRent");
      const maintPct = val("pMaint");
      const mgmtPct = val("pMgmt");

      const cPrice = val("cPrice") || 1;
      const cRent = val("cRent");
      const apprec = val("pApprec");
      const yrs = val("pYears") || 10;

      const downAmt = price * (downPct / 100);
      const loan = Math.max(0, price - downAmt);
      const r = (rate / 100) / 12;
      const n = 360;
      const mort = loan > 0 ? (r === 0 ? loan / n : loan * (r * Math.pow(1 + r, n)) / (Math.pow(1 + r, n) - 1)) : 0;
      const maintMo = (price * (maintPct / 100)) / 12;
      const mgmtMo = rent * (mgmtPct / 100);
      const resNet = rent - mort - maintMo - mgmtMo;

      const commNet = cRent;
      const capRate = (cRent * 12 / cPrice) * 100;
      const resFuture = price * Math.pow(1 + apprec / 100, yrs);
      const commFuture = cPrice * Math.pow(1 + apprec / 100, yrs);

      document.getElementById("oMort").textContent = fmt(mort);
      const resEl = document.getElementById("oResNet");
      resEl.textContent = fmt(resNet);
      document.getElementById("oCommNet").textContent = fmt(commNet);
      document.getElementById("oCap").textContent = capRate.toFixed(2) + "%";
      document.getElementById("oResVal").textContent = fmt(resFuture);
      document.getElementById("oCommVal").textContent = fmt(commFuture);

      const alertEl = document.getElementById("propAlert");
      if (resNet < 0) {{
        alertEl.className = "note note--warn";
        alertEl.innerHTML = `{icon_warn}<p>Warning: this rental loses ${{fmt(-resNet)}} a month before vacancies and repairs. The NNN lease brings in ${{fmt(commNet)}} a month (${{capRate.toFixed(1)}}% a year).</p>`;
      }} else {{
        alertEl.className = "note note--ok";
        alertEl.innerHTML = `{icon_ok}<p>Done: this rental keeps ${{fmt(resNet)}} a month. The NNN lease brings in ${{fmt(commNet)}} a month and the tenant pays upkeep.</p>`;
      }}

      document.getElementById("propTable").innerHTML = `
        <tr><th scope="row">Cash up front</th><td class="num">${{fmt(downAmt)}}</td><td class="num">${{fmt(cPrice)}}</td></tr>
        <tr><th scope="row">Rent per month</th><td class="num">${{fmt(rent)}}</td><td class="num">${{fmt(cRent)}}</td></tr>
        <tr><th scope="row">Mortgage per month</th><td class="num">${{fmt(-mort)}}</td><td class="num">$0</td></tr>
        <tr><th scope="row">Upkeep and management</th><td class="num">${{fmt(-(maintMo + mgmtMo))}}</td><td class="num">$0</td></tr>
        <tr><th scope="row">Net per month</th><td class="num">${{fmt(resNet)}}</td><td class="num">${{fmt(commNet)}}</td></tr>
        <tr><th scope="row">Value after ${{yrs}} years</th><td class="num">${{fmt(resFuture)}}</td><td class="num">${{fmt(commFuture)}}</td></tr>
      `;
    }}
    calcProp();
    </script>
    """
    bp = base_path(cfg)
    return rel, render_page(cfg, rel, title, desc, body, kind="app", app={"name": "PropYield Commercial NNN Analyzer", "category": "FinanceApplication"},
                            related=RELATED_APPS(bp, rel))


def build_passive_income_app(cfg: SiteConfig, market: dict[str, Any]) -> tuple[str, str]:
    rel = "apps/passive-income-planner.html"
    title = "DiviFlow savings and dividend income planner"
    desc = (
        "Find the savings balance or dividend portfolio for a weekly income goal, then see how monthly investing "
        "and reinvested dividends grow it. Shows USD, GBP, EUR or KRW."
    )
    icon_ok, icon_warn = ICON_OK, ICON_WARN
    fx_label = (f"Currency conversion uses European Central Bank reference rates for {market['fx_date']}."
                if is_live(market) else "Currency conversion uses example rates, not today's rates.")
    fx_json = json.dumps(market["fx_rates"])
    body = f"""
    <header class="page-head">
      <h1>Plan a weekly income from savings or dividends</h1>
      <p class="lead">Enter a weekly income goal to see the savings balance or dividend portfolio it takes, then see how investing each month and reinvesting dividends grows a portfolio. Results are before tax.</p>
    </header>
    <div class="grid-2">
      <section class="panel" aria-labelledby="goal-t">
        <h2 id="goal-t">Income goal</h2>
        <div class="app-form">
          <div class="field"><label for="dWeekly">Weekly income goal (USD)</label><input id="dWeekly" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="100" oninput="calcDivi()">
            <div class="chips">
              <button type="button" class="chip" onclick="setWeekly(100)">$100</button>
              <button type="button" class="chip" onclick="setWeekly(250)">$250</button>
              <button type="button" class="chip" onclick="setWeekly(500)">$500</button>
              <button type="button" class="chip" onclick="setWeekly(1000)">$1,000</button>
            </div></div>
          <div class="field"><label for="dHysa">Savings APY (%)</label><input id="dHysa" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="4.20" oninput="calcDivi()"></div>
          <div class="field"><label for="dYield">Dividend yield (%)</label><input id="dYield" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="2.97" oninput="calcDivi()"></div>
          <div class="field"><label for="dCur">Show amounts in</label>
            <select id="dCur" onchange="calcDivi()">
              <option value="USD">USD ($)</option>
              <option value="GBP">GBP (£)</option>
              <option value="EUR">EUR (€)</option>
              <option value="KRW">KRW (₩)</option>
            </select></div>
        </div>
      </section>
      <section class="panel" aria-labelledby="drip-t">
        <h2 id="drip-t">Monthly investing</h2>
        <div class="app-form">
          <div class="field"><label for="dInit">Starting amount (USD)</label><input id="dInit" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="10000" oninput="calcDivi()"></div>
          <div class="field"><label for="dMonthly">Added each month (USD)</label><input id="dMonthly" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="500" oninput="calcDivi()"></div>
          <div class="field"><label for="dGrowth">Price growth per year (%)</label><input id="dGrowth" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="4.5" oninput="calcDivi()"></div>
          <div class="field"><label for="dYears">Years</label><input id="dYears" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="15" oninput="calcDivi()"></div>
        </div>
      </section>
    </div>
    <div id="fdicAlert" class="note" role="status"></div>
    <div class="kpi-grid" role="list">
      <div class="kpi" role="listitem"><span class="kpi-label">Savings balance needed</span><span class="kpi-val" id="kHysaCap">$0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Dividend portfolio needed</span><span class="kpi-val" id="kDivCap">$0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Extra interest vs 0.38%</span><span class="kpi-val" id="kExtra">$0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Portfolio at the end</span><span class="kpi-val" id="kDripBal">$0</span></div>
      <div class="kpi" role="listitem"><span class="kpi-label">Weekly dividend at the end</span><span class="kpi-val" id="kDripWk">$0</span></div>
    </div>
    <p class="source-note">{fx_label} APY, yield and growth are example assumptions you can change.</p>

    <script>
    const FX = {fx_json};
    const SYM = {{ USD: "$", GBP: "£", EUR: "€", KRW: "₩" }};
    function setWeekly(w) {{ const i = document.getElementById("dWeekly"); i.value = w; calcDivi(); i.focus(); }}
    function val(id) {{ return Number(String(document.getElementById(id).value).replace(/[^0-9.]/g, "")) || 0; }}
    function fmtC(usdVal, cur) {{
      const val = usdVal * (FX[cur] || 1);
      return SYM[cur] + Math.round(val).toLocaleString();
    }}
    function calcDivi() {{
      const cur = document.getElementById("dCur").value;
      const wk = val("dWeekly");
      const hysa = val("dHysa") || 0.01;
      const dy = val("dYield") || 0.01;
      const init = val("dInit");
      const mo = val("dMonthly");
      const growth = val("dGrowth");
      const yrs = val("dYears") || 10;

      const annual = wk * 52;
      const hysaCap = annual / (hysa / 100);
      const divCap = annual / (dy / 100);
      const extraOnInit = init * ((hysa - 0.38) / 100);

      let bal = init;
      const mRate = ((dy + growth) / 100) / 12;
      for (let i = 0; i < yrs * 12; i++) {{ bal = bal * (1 + mRate) + mo; }}
      const futWk = (bal * (dy / 100)) / 52;

      document.getElementById("kHysaCap").textContent = fmtC(hysaCap, cur);
      document.getElementById("kDivCap").textContent = fmtC(divCap, cur);
      document.getElementById("kExtra").textContent = "+" + fmtC(extraOnInit, cur);
      document.getElementById("kDripBal").textContent = fmtC(bal, cur);
      document.getElementById("kDripWk").textContent = fmtC(futWk, cur) + "/wk";

      const al = document.getElementById("fdicAlert");
      if (hysaCap > 250000) {{
        al.className = "note note--warn";
        al.innerHTML = `{icon_warn}<p>Warning: the savings balance (${{fmtC(hysaCap, cur)}}) is above the FDIC limit of $250,000 per bank (UK FSCS: £120,000). Split it across insured banks.</p>`;
      }} else {{
        al.className = "note note--ok";
        al.innerHTML = `{icon_ok}<p>Done: the savings balance (${{fmtC(hysaCap, cur)}}) fits within the FDIC limit of $250,000 per bank.</p>`;
      }}
    }}
    calcDivi();
    </script>
    """
    bp = base_path(cfg)
    return rel, render_page(cfg, rel, title, desc, body, kind="app", app={"name": "DiviFlow Passive Income Planner", "category": "FinanceApplication"},
                            related=RELATED_APPS(bp, rel))


def build_pod_studio_app(cfg: SiteConfig, market: dict[str, Any]) -> tuple[str, str]:
    rel = "apps/public-domain-pod-studio.html"
    title = "PD-POD Studio public-domain print maker"
    desc = (
        "Pick a public-domain work such as Sherlock Holmes, Alice or Dracula, write a slogan, download a print-ready "
        "SVG and check the margin per order. Status notes are not legal advice."
    )
    catalog_json = json.dumps(
        [
            {
                "slug": item.slug,
                "name": item.name,
                "creator": item.creator,
                "pd_year": item.pd_year,
                "safe_scope": item.safe_scope,
                "caution": item.caution,
                "slogans": list(item.slogans),
                "tags": list(item.etsy_tags),
                "accent": item.accent_color,
                "motif": item.motif_label,
            }
            for item in PUBLIC_DOMAIN_CATALOG
        ],
        ensure_ascii=False,
    )
    body = f"""
    <header class="page-head">
      <h1>Make a print file from a public-domain work</h1>
      <p class="lead">Pick a work, write a slogan and download a print-ready SVG for a shirt or poster. Each work shows what is safe to use and what is still protected (not legal advice).</p>
    </header>
    <div class="grid-2">
      <section class="panel" aria-labelledby="pick-t">
        <h2 id="pick-t">Work and slogan</h2>
        <div class="app-form">
          <div class="field"><label for="pdSelect">Public-domain work</label><select id="pdSelect" onchange="onSelectPD()"></select></div>
          <div class="field"><label for="pdSloganSel">Slogan idea</label><select id="pdSloganSel" onchange="syncSlogan()"></select></div>
          <div class="field"><label for="pdCustom">Your headline</label><input id="pdCustom" autocomplete="off" oninput="renderSVG()"></div>
          <div class="field"><label for="pdBg">Background color</label>
            <select id="pdBg" onchange="renderSVG()">
              <option value="#111111">Black</option>
              <option value="#1e293b">Navy</option>
              <option value="#f8fafc">Off-white</option>
              <option value="#14532d">Forest green</option>
            </select></div>
        </div>
        <div id="pdSafety"></div>
        <div class="actions">
          <button class="btn btn-primary" type="button" onclick="downloadSVG()">Download SVG</button>
          <button class="btn btn-secondary" type="button" onclick="copyTags()">Copy search tags</button>
        </div>
      </section>
      <section class="panel" aria-labelledby="prev-t">
        <h2 id="prev-t">Preview</h2>
        <div id="svgWrap" class="svg-wrap"></div>
        <p class="muted">Search tags: <span id="tagPreview"></span></p>
      </section>
    </div>
    <section class="sec" aria-labelledby="mg-t">
      <h2 id="mg-t">Margin per order</h2>
      <div class="grid-2">
        <div class="app-form">
          <div class="field"><label for="podPrice">Retail price (USD)</label><input id="podPrice" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="24" oninput="calcPod()"></div>
          <div class="field"><label for="podCost">Printing and shipping (USD)</label><input id="podCost" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="13.50" oninput="calcPod()"></div>
          <div class="field"><label for="podFee">Marketplace fees (%)</label><input id="podFee" type="text" inputmode="decimal" enterkeyhint="done" autocomplete="off" value="13.5" oninput="calcPod()"></div>
          <div class="field"><label for="podTarget">Weekly profit goal (USD)</label><input id="podTarget" type="text" inputmode="numeric" enterkeyhint="done" autocomplete="off" value="100" oninput="calcPod()"></div>
        </div>
        <div class="kpi-grid" role="list">
          <div class="kpi" role="listitem"><span class="kpi-label">Profit per order</span><span class="kpi-val" id="oPodProf">$0</span></div>
          <div class="kpi" role="listitem"><span class="kpi-label">Margin</span><span class="kpi-val" id="oPodMarg">0%</span></div>
          <div class="kpi" role="listitem"><span class="kpi-label">Orders a week</span><span class="kpi-val" id="oPodOrders">0</span></div>
          <div class="kpi" role="listitem"><span class="kpi-label">Profit a year</span><span class="kpi-val" id="oPodAnn">$0</span></div>
        </div>
      </div>
      <p class="source-note">Default price, costs and 13.5% fees are example assumptions. Check your print partner and marketplace for current fees.</p>
    </section>

    <script>
    const PD_ITEMS = {catalog_json};
    let currentItem = PD_ITEMS[0];

    const pdSel = document.getElementById("pdSelect");
    pdSel.innerHTML = PD_ITEMS.map((x, i) => `<option value="${{i}}">${{x.name}} — ${{x.pd_year}}</option>`).join("");

    function onSelectPD() {{
      currentItem = PD_ITEMS[Number(pdSel.value) || 0];
      const slSel = document.getElementById("pdSloganSel");
      slSel.innerHTML = currentItem.slogans.map(s => `<option value="${{s.replace(/"/g, '&quot;')}}">${{s}}</option>`).join("");
      document.getElementById("pdCustom").value = currentItem.slogans[0];
      const ok = document.createElement("div"), warn = document.createElement("div");
      ok.className = "note note--ok"; ok.innerHTML = `{ICON_OK}<p></p>`; ok.querySelector("p").textContent = "Done: " + currentItem.safe_scope;
      warn.className = "note note--warn"; warn.innerHTML = `{ICON_WARN}<p></p>`; warn.querySelector("p").textContent = "Warning: " + currentItem.caution;
      document.getElementById("pdSafety").replaceChildren(ok, warn);
      document.getElementById("tagPreview").textContent = currentItem.tags.join(", ");
      renderSVG();
    }}

    function syncSlogan() {{
      document.getElementById("pdCustom").value = document.getElementById("pdSloganSel").value;
      renderSVG();
    }}

    function escapeXml(s) {{
      return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
    }}

    function buildSVGString() {{
      const bg = document.getElementById("pdBg").value;
      const fg = bg === "#f8fafc" ? "#0f172a" : "#f8fafc";
      const txt = document.getElementById("pdCustom").value || currentItem.slogans[0];
      const words = txt.split(" ");
      const mid = Math.ceil(words.length / 2);
      const line1 = escapeXml(words.slice(0, mid).join(" "));
      const line2 = escapeXml(words.slice(mid).join(" "));
      return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 460" width="340" height="372">
        <rect width="420" height="460" rx="18" fill="${{bg}}"/>
        <rect x="24" y="24" width="372" height="412" rx="12" fill="none" stroke="${{currentItem.accent}}" stroke-width="3" stroke-dasharray="8 6"/>
        <text x="210" y="92" text-anchor="middle" fill="${{currentItem.accent}}" font-family="Georgia,serif" font-size="16" font-weight="700" letter-spacing="4">${{escapeXml(currentItem.motif)}}</text>
        <line x1="90" y1="114" x2="330" y2="114" stroke="${{currentItem.accent}}" stroke-width="1.5"/>
        <text x="210" y="210" text-anchor="middle" fill="${{fg}}" font-family="Georgia,serif" font-size="26" font-weight="700">${{line1}}</text>
        <text x="210" y="252" text-anchor="middle" fill="${{fg}}" font-family="Georgia,serif" font-size="26" font-weight="700">${{line2}}</text>
        <line x1="120" y1="310" x2="300" y2="310" stroke="${{currentItem.accent}}" stroke-width="1.5"/>
        <text x="210" y="352" text-anchor="middle" fill="${{fg}}" opacity="0.78" font-family="sans-serif" font-size="13" letter-spacing="2">${{escapeXml(currentItem.name.toUpperCase())}}</text>
        <text x="210" y="380" text-anchor="middle" fill="${{currentItem.accent}}" font-family="sans-serif" font-size="13">PUBLIC DOMAIN EDITION</text>
      </svg>`;
    }}

    function renderSVG() {{
      document.getElementById("svgWrap").innerHTML = buildSVGString();
    }}

    function downloadSVG() {{
      const blob = new Blob([buildSVGString()], {{ type: "image/svg+xml" }});
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = currentItem.slug + "-pod-design.svg";
      a.click();
    }}

    function copyTags() {{
      window.wsCopy(currentItem.tags.join(", "));
    }}

    function val(id) {{ return Number(String(document.getElementById(id).value).replace(/[^0-9.]/g, "")) || 0; }}
    function calcPod() {{
      const price = val("podPrice");
      const cost = val("podCost");
      const feePct = val("podFee");
      const target = val("podTarget");
      const net = price - cost - (price * feePct / 100);
      const margin = price > 0 ? (net / price) * 100 : 0;
      const orders = net > 0 ? Math.ceil(target / net) : 0;
      document.getElementById("oPodProf").textContent = "$" + net.toFixed(2);
      document.getElementById("oPodMarg").textContent = margin.toFixed(1) + "%";
      document.getElementById("oPodOrders").textContent = orders + " / wk";
      document.getElementById("oPodAnn").textContent = "$" + Math.round(orders * 52 * Math.max(0, net)).toLocaleString();
    }}

    onSelectPD();
    calcPod();
    </script>
    """
    bp = base_path(cfg)
    return rel, render_page(cfg, rel, title, desc, body, kind="app", app={"name": "PD-POD Studio Public Domain Print Generator", "category": "DesignApplication"},
                            related=RELATED_APPS(bp, rel))


def build_all_micro_apps(cfg: SiteConfig, market: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        build_clutch_app(cfg, market),
        build_property_app(cfg, market),
        build_passive_income_app(cfg, market),
        build_pod_studio_app(cfg, market),
    ]
