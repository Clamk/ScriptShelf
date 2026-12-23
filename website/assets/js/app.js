/* Script Shelf: catalogue front end.
 * Reads catalogue/scripts.json and the script files themselves (relative paths,
 * so it works under a GitHub Pages project path and on a local server).
 * Routes (hash based, so refresh and direct links work on static hosting):
 *   #/                         catalogue (optional ?q=..&c=..)
 *   #/script/<id>              one script
 */
(function () {
  "use strict";

  var CATALOGUE_URL = "catalogue/scripts.json";

  var app = document.getElementById("app");
  var data = null;            // parsed catalogue
  var scripts = [];           // catalogue entries + derived fields
  var byId = Object.create(null);
  var catById = Object.create(null);
  var fileCache = Object.create(null);  // path -> Promise<{ text, bytes }>
  var filters = { q: "", cat: "" };
  var lastHomeHash = "#/";
  var homeScroll = 0;

  // ---------- theme switch (Light / Dark / Auto) ----------
  // index.html applies the saved theme before the page is drawn; this wires up the buttons.
  (function () {
    var root = document.documentElement;
    var mq = window.matchMedia("(prefers-color-scheme: light)");
    var pref = "dark";
    try { pref = localStorage.getItem("theme") || "dark"; } catch (e) {}
    function apply() {
      var light = pref === "light" || (pref === "auto" && mq.matches);
      root.setAttribute("data-theme", light ? "light" : "dark");
      document.querySelectorAll("#themeSwitch [data-theme-pref]").forEach(function (b) {
        b.setAttribute("aria-pressed", String(b.getAttribute("data-theme-pref") === pref));
      });
    }
    var sw = document.getElementById("themeSwitch");
    if (sw) sw.addEventListener("click", function (e) {
      var b = e.target.closest("[data-theme-pref]");
      if (!b) return;
      pref = b.getAttribute("data-theme-pref");
      try { localStorage.setItem("theme", pref); } catch (err) {}
      apply();
    });
    if (mq.addEventListener) mq.addEventListener("change", function () { if (pref === "auto") apply(); });
    apply();
  })();

  // ---------- helpers ----------
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function norm(s) {
    return String(s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  }
  // `code` spans for things that look like commands, paths or switches inside documented text
  function inline(s) {
    return esc(s).replace(/(^|[\s(])((?:\.\\|[A-Za-z]:\\|-[A-Za-z]|\$[A-Za-z_]|&lt;)[^\s,;)]*)/g, function (m, pre, tok) {
      var tail = (tok.match(/[.:]+$/) || [""])[0];   // sentence punctuation stays outside
      return pre + "<code>" + tok.slice(0, tok.length - tail.length) + "</code>" + tail;
    });
  }
  function fileName(p) { return p.split("/").pop(); }
  function catLabel(id) { return catById[id] ? catById[id].label : id; }
  function catColor(id) { return "var(--cat-" + (/^[a-z0-9-]+$/.test(id) ? id : "other") + ", var(--cat-other))"; }
  function githubUrl(path, kind) {
    var r = data.repository;
    var base = "https://github.com/" + encodeURIComponent(r.owner) + "/" + encodeURIComponent(r.name);
    if (!path) return base;
    return base + "/" + (kind || "blob") + "/" + encodeURIComponent(r.branch) + "/" + path.split("/").map(encodeURIComponent).join("/");
  }
  // The script's own folder on GitHub. A loose file (scripts/<category>/file) has none: link to the
  // file itself, because deleting its folder there would delete the whole category.
  function githubFolderUrl(s) {
    var parts = s.path.split("/");
    return parts.length > 3 ? githubUrl(parts.slice(0, 3).join("/"), "tree") : githubUrl(s.path);
  }
  // GitHub's own delete page (it asks to sign in and to confirm). Same rule as above for loose files.
  function deleteUrl(s) {
    var parts = s.path.split("/");
    return parts.length > 3 ? githubUrl(parts.slice(0, 3).join("/"), "tree/delete") : githubUrl(s.path, "delete");
  }
  function deleteHtml(s) {
    return '<a class="btn btn--danger" href="' + esc(deleteUrl(s)) + '" target="_blank" rel="noopener" title="Opens GitHub, which asks you to confirm">' + ICON.trash + "<span>Delete</span></a>";
  }
  function fileUrl(path) { return path.split("/").map(encodeURIComponent).join("/"); }
  // HTML tools run in the browser: the site serves them as normal pages, so they open without a download
  function isPage(path) { return /\.html?$/i.test(path); }
  function openHtml(path) {
    return '<a class="btn btn--primary" id="openBtn" href="' + esc(fileUrl(path)) + '" target="_blank" rel="noopener" title="Opens the tool in a new tab">' + ICON.open + "<span>Open</span></a>";
  }
  // Script made of several files: one ZIP keeps them in the right folders (written by the build)
  function bundleHtml(s) {
    return '<a class="btn" href="' + esc(fileUrl(s.bundle)) + '" download="' + esc(s.path.split("/")[2]) + '.zip">' + ICON.download + "<span>Download all (ZIP)</span></a>";
  }
  function badgeHtml(s) {
    if (s.auto) return '<span class="badge badge--untested" title="Listed from the file itself; no full description yet">No details yet</span>';
    if (s.example) return '<span class="badge badge--example">Example</span>';
    return s.tested_on ? "" : '<span class="badge badge--untested">Untested</span>';
  }
  function fmtDate(iso) {
    if (!iso) return "";
    var d = new Date(iso + "T00:00:00");
    return isNaN(d) ? iso : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }
  // Scripts are stored as written, so not all are UTF-8: Excel exports VBA modules as Windows-1252,
  // some PowerShell tools save UTF-16. Reading those as UTF-8 would garble the accents.
  function decode(buffer) {
    var b = new Uint8Array(buffer);
    if (b[0] === 0xFF && b[1] === 0xFE) return new TextDecoder("utf-16le").decode(buffer);
    if (b[0] === 0xFE && b[1] === 0xFF) return new TextDecoder("utf-16be").decode(buffer);
    try { return new TextDecoder("utf-8", { fatal: true }).decode(buffer); }
    catch (e) { return new TextDecoder("windows-1252").decode(buffer); }
  }
  function isText(buffer) {         // an Excel add-in, an image... contains zero bytes; text does not
    var b = new Uint8Array(buffer, 0, Math.min(buffer.byteLength, 8000));
    return (b[0] === 0xFF && b[1] === 0xFE) || (b[0] === 0xFE && b[1] === 0xFF) || b.indexOf(0) < 0;
  }
  function loadFile(path) {         // -> Promise<{ text, bytes }>; text is null when the file is not text
    if (!fileCache[path]) {
      fileCache[path] = fetch(fileUrl(path), { cache: "no-cache" }).then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.arrayBuffer();
      }).then(function (buffer) { return { text: isText(buffer) ? decode(buffer) : null, bytes: buffer.byteLength }; });
      fileCache[path].catch(function () { delete fileCache[path]; });
    }
    return fileCache[path];
  }
  var ICON = {
    copy: '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M9 9h10v11H9zM5 15V4h10"/></svg>',
    download: '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M12 4v11m-5-5 5 5 5-5M5 20h14"/></svg>',
    done: '<svg class="icon-done" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" d="M5 13l5 5L19 7"/></svg>',
    open: '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6"/></svg>',
    trash: '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
    gh: '<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>'
  };

  // ---------- routing ----------
  function parseHash() {
    var h = location.hash.replace(/^#/, "") || "/";
    var qi = h.indexOf("?");
    var path = qi >= 0 ? h.slice(0, qi) : h;
    var params = new URLSearchParams(qi >= 0 ? h.slice(qi + 1) : "");
    var m = path.match(/^\/script\/([^/?#]+)\/?$/);
    if (m) {
      var id = m[1];
      try { id = decodeURIComponent(id); } catch (e) { /* mistyped link: shown as "not found" */ }
      return { view: "script", id: id };
    }
    return {
      view: "home",
      q: params.get("q") || "",
      cat: params.get("c") || ""
    };
  }
  function homeHash(f) {
    var p = new URLSearchParams();
    if (f.q) p.set("q", f.q);
    if (f.cat) p.set("c", f.cat);
    var s = p.toString();
    return "#/" + (s ? "?" + s : "");
  }
  function syncHash() {       // update the address without re-rendering the page
    var h = homeHash(filters);
    lastHomeHash = h;
    if (location.hash !== h && !(h === "#/" && !location.hash)) history.replaceState(null, "", h);
  }
  function route() {
    if (!data) return;
    var r = parseHash();
    if (r.view === "script") {
      if (document.querySelector(".browse")) homeScroll = window.scrollY;
      renderScript(r.id);
    } else {
      filters = { q: r.q, cat: catById[r.cat] ? r.cat : "" };
      lastHomeHash = homeHash(filters);
      renderHome();
    }
  }

  // ---------- search ----------
  function matches(s, f) {
    if (f.cat && s.category !== f.cat) return false;
    if (f.q) {
      var words = norm(f.q).split(/\s+/).filter(Boolean);
      for (var i = 0; i < words.length; i++) if (s._hay.indexOf(words[i]) < 0) return false;
    }
    return true;
  }
  function score(s, q) {
    if (!q) return 0;
    var words = norm(q).split(/\s+/).filter(Boolean);
    var name = norm(s.name), tags = norm(s.tags.join(" "));
    var sc = 0;
    words.forEach(function (w) { if (name.indexOf(w) >= 0) sc += 3; else if (tags.indexOf(w) >= 0) sc += 2; else if (norm(s.summary).indexOf(w) >= 0) sc += 1; });
    return sc;
  }
  function filtersActive() { return !!(filters.q || filters.cat); }

  // ---------- home: categories | list | preview ----------
  var selectedId = "";                                  // script shown in the preview pane
  var wide = window.matchMedia("(min-width: 901px)");   // narrower: no preview, rows open the script page

  function renderHome() {
    document.title = data.title;
    app.innerHTML =
      '<h1 class="visually-hidden">' + esc(data.title) + "</h1>" +
      '<div class="browse">' +
      '<div class="side"><nav class="cats" id="cats" aria-label="Categories"></nav>' + addHtml() + "</div>" +
      '<section class="results" aria-label="Scripts">' +
      '<div class="results__head"><span id="resultCount" aria-live="polite"></span></div>' +
      '<div class="rows" id="rows"></div>' +
      "</section>" +
      '<aside class="preview" id="preview" aria-label="Selected script"></aside>' +
      "</div>";
    document.getElementById("q").value = filters.q;
    renderCategories();
    updateHome();
    window.scrollTo(0, homeScroll);
    homeScroll = 0;
  }

  function renderCategories() {
    var cats = data.categories.filter(function (c) { return scripts.some(function (s) { return s.category === c.id; }); });
    var btn = function (id, label, n) {
      return '<button type="button" class="cat" data-cat="' + esc(id) + '" aria-pressed="' + (filters.cat === id) + '">' +
        (id ? '<span class="dot" style="--c:' + catColor(id) + '"></span>' : "") +
        '<span class="cat__label">' + esc(label) + '</span><span class="cat__n">' + n + "</span></button>";
    };
    var nav = document.getElementById("cats");
    nav.innerHTML = btn("", "All scripts", scripts.length) + cats.map(function (c) {
      return btn(c.id, c.label, scripts.filter(function (s) { return s.category === c.id; }).length);
    }).join("");
    nav.onclick = function (e) {
      var b = e.target.closest("[data-cat]");
      if (!b) return;
      filters.cat = b.getAttribute("data-cat");
      nav.querySelectorAll(".cat").forEach(function (x) { x.setAttribute("aria-pressed", String(x === b)); });
      syncHash();
      updateHome();
    };
  }

  // "Add a script": pick a category, GitHub opens on that folder's upload page
  function addHtml() {
    var link = function (folder, label, color) {
      return '<a href="' + esc(githubUrl(folder, "upload")) + '" target="_blank" rel="noopener">' +
        '<span class="dot" style="--c:' + color + '"></span>' + esc(label) + "</a>";
    };
    return '<details class="add"><summary>+ Add a script</summary><div class="add__menu">' +
      "<p>Pick a category. GitHub opens: drop the file there, then <b>Commit changes</b>.</p>" +
      data.categories.filter(function (c) { return c.id !== "other"; }).map(function (c) {
        return link("scripts/" + c.id, c.label, catColor(c.id));
      }).join("") +
      '<p class="add__draft">Not finished? It stays off this site:</p>' + link("drafts", "Drafts", "var(--faint)") +
      "</div></details>";
  }

  // Shortcuts on a row, as icons: the same actions as the buttons of the preview
  function rowTools(s) {
    var link = function (kind, href, icon, text, more) {
      return '<a class="row__btn row__btn--' + kind + '" href="' + esc(href) + '" ' + more + ' title="' + esc(text) + '" aria-label="' + esc(text + ": " + s.name) + '">' + icon + "</a>";
    };
    var tab = 'target="_blank" rel="noopener"';
    return (isPage(s.path) ? link("open", fileUrl(s.path), ICON.open, "Open in a new tab", tab) : "") +
      (s.bundle ? link("download", fileUrl(s.bundle), ICON.download, "Download all files (ZIP)", 'download="' + esc(s.path.split("/")[2]) + '.zip"')
        : link("download", fileUrl(s.path), ICON.download, "Download", 'download="' + esc(fileName(s.path)) + '"')) +
      '<button type="button" class="row__btn row__btn--copy" title="Copy code" aria-label="' + esc("Copy code: " + s.name) + '">' + ICON.copy + ICON.done +
      '<span class="visually-hidden" aria-live="polite"></span></button>' +
      link("github", githubFolderUrl(s), ICON.gh, "View on GitHub", tab) +
      link("delete", deleteUrl(s), ICON.trash, "Delete on GitHub (asks you to confirm)", tab);
  }

  function rowHtml(s) {
    return '<div class="row" data-id="' + esc(s.id) + '" aria-current="' + (s.id === selectedId) + '">' +
      '<a class="row__main" href="#/script/' + encodeURIComponent(s.id) + '">' +
      '<span class="row__name">' + esc(s.name) + "</span>" +
      '<span class="row__cat"><span class="dot" style="--c:' + catColor(s.category) + '"></span>' + esc(catLabel(s.category)) + "</span></a>" +
      '<span class="row__tools">' + rowTools(s) + "</span></div>";
  }

  function previewHtml(s) {
    var file = fileName(s.path);
    return '<div class="preview__meta"><span class="card__cat"><span class="dot" style="--c:' + catColor(s.category) + '"></span>' +
      esc(catLabel(s.category)) + (s.language && s.language !== catLabel(s.category) ? " · " + esc(s.language) : "") + "</span>" + badgeHtml(s) + "</div>" +
      "<h2>" + esc(s.name) + "</h2>" +
      "<p>" + esc(s.summary) + "</p>" +
      (s.tags.length ? '<div class="preview__tags">' + s.tags.map(function (t) {
        return '<a class="tag" href="#/?q=' + encodeURIComponent(t) + '">' + esc(t) + "</a>";
      }).join("") + "</div>" : "") +
      '<div class="preview__file">' + esc(file) + "</div>" +
      '<div class="actions">' +
      (isPage(s.path) ? openHtml(s.path) + '<a class="btn" href="#/script/' + encodeURIComponent(s.id) + '">Details</a>'
        : '<a class="btn btn--primary" href="#/script/' + encodeURIComponent(s.id) + '">Open full page</a>') +
      (s.bundle ? bundleHtml(s) : '<a class="btn" href="' + esc(fileUrl(s.path)) + '" download="' + esc(file) + '">' + ICON.download + "<span>Download</span></a>") +
      '<button type="button" class="btn" id="previewCopy">' + ICON.copy + "<span>Copy code</span></button>" +
      '<a class="btn" href="' + esc(githubFolderUrl(s)) + '" target="_blank" rel="noopener" title="Open this script on GitHub">' + ICON.gh + "<span>GitHub</span></a>" + deleteHtml(s) +
      "</div>";
  }

  function select(id) {
    selectedId = id;
    document.querySelectorAll("#rows .row").forEach(function (r) { r.setAttribute("aria-current", String(r.getAttribute("data-id") === id)); });
    var pane = document.getElementById("preview");
    var s = byId[id];
    pane.hidden = !s;
    if (!s) return;
    pane.innerHTML = previewHtml(s);
    var copy = document.getElementById("previewCopy");
    copy.onclick = function () { copyCode(s.path, copy); };
  }

  function updateHome() {
    var active = filtersActive();
    var list = scripts.filter(function (s) { return matches(s, filters); });
    list.sort(function (a, b) { return score(b, filters.q) - score(a, filters.q) || a.name.localeCompare(b.name); });
    document.getElementById("resultCount").innerHTML = active
      ? esc(list.length + " of " + plural(scripts.length, "script")) + ' · <button type="button" class="link-btn" data-clear>clear</button>'
      : esc(plural(scripts.length, "script"));
    var rows = document.getElementById("rows");
    if (!list.length) {
      rows.innerHTML = '<div class="empty"><h2>No script matches</h2>' +
        "<p>Try fewer or different words, or choose another category.</p>" +
        '<button type="button" class="btn" data-clear>Clear search and filters</button></div>';
    } else {
      rows.innerHTML = list.map(rowHtml).join("");
    }
    if (!list.some(function (s) { return s.id === selectedId; })) selectedId = list.length ? list[0].id : "";
    select(selectedId);

    rows.onclick = function (e) {
      var copy = e.target.closest(".row__btn--copy");
      if (copy) { copyCode(byId[copy.closest(".row").getAttribute("data-id")].path, copy); return; }
      var link = e.target.closest(".row__main");
      var r = link && link.parentNode;
      if (!r || !wide.matches || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
      e.preventDefault();                   // wide screens: show it in the preview instead of leaving the page
      select(r.getAttribute("data-id"));
    };
    rows.onkeydown = function (e) {         // arrow keys move through the list
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      var r = e.target.closest(".row");
      var next = r && (e.key === "ArrowDown" ? r.nextElementSibling : r.previousElementSibling);
      if (!next || !next.classList.contains("row")) return;
      e.preventDefault();
      next.querySelector(".row__main").focus();
      if (wide.matches) select(next.getAttribute("data-id"));
    };
    document.querySelectorAll("#app [data-clear]").forEach(function (b) {
      b.onclick = function () {
        filters = { q: "", cat: "" };
        document.getElementById("q").value = "";
        document.querySelectorAll("#cats .cat").forEach(function (x) { x.setAttribute("aria-pressed", String(x.getAttribute("data-cat") === "")); });
        syncHash();
        updateHome();
      };
    });
  }

  // ---------- script view ----------
  function listPanel(title, items, ordered, extraClass) {
    var body = items && items.length
      ? "<" + (ordered ? "ol" : "ul") + ">" + items.map(function (x) { return "<li>" + inline(x) + "</li>"; }).join("") + "</" + (ordered ? "ol" : "ul") + ">"
      : '<p class="none">Not documented yet.</p>';
    return '<section class="panel' + (extraClass ? " " + extraClass : "") + '"><h2>' + esc(title) + "</h2>" + body + "</section>";
  }

  function renderScript(id) {
    var s = byId[id];
    if (!s) {
      document.title = "Not found · " + data.title;
      app.innerHTML = '<a class="back" href="' + esc(lastHomeHash) + '">← All scripts</a>' +
        '<div class="empty"><h2>Script not found</h2><p>There is no script with the id <code>' + esc(id) +
        "</code>. It may have been renamed or removed.</p><a class=\"btn\" href=\"#/\">Browse the catalogue</a></div>";
      window.scrollTo(0, 0);
      return;
    }
    document.title = s.name + " · " + data.title;
    var file = fileName(s.path);
    // every file of the script: main, supporting files, older/other versions
    var files = [{ path: s.path, label: "Main", kind: "main" }]
      .concat(s.supporting_files.map(function (f) { return { path: f.path, label: f.label, kind: "support" }; }))
      .concat((s.versions || []).map(function (f) { return { path: f.path, label: f.label, kind: "version", date: f.date, note: f.note }; }));
    var tabs = files.length > 1
      ? '<div class="file-tabs" role="tablist" aria-label="Files of this script">' + files.map(function (f, i) {
          return '<button type="button" role="tab" class="file-tab' + (f.kind === "version" ? " file-tab--version" : "") + '" data-file="' + i + '" aria-selected="' + (i === 0) + '">' +
            '<span class="file-tab__name">' + esc(fileName(f.path)) + "</span>" +
            '<span class="file-tab__label">' + esc(f.kind === "version" ? "version · " + f.label : f.label) + "</span></button>";
        }).join("") + "</div>"
      : "";
    var facts = [
      ["Language", esc(s.language)],
      ["File", "<code>" + esc(file) + "</code>"],
      ["Path", '<a href="' + esc(githubUrl(s.path)) + '" target="_blank" rel="noopener"><code>' + esc(s.path) + "</code></a>"],
      ["Added", s.added ? esc(fmtDate(s.added)) : null],
      ["Written", s.created ? esc(fmtDate(s.created)) : null],
      ["Tested on", s.tested_on ? esc(s.tested_on) : null]
    ].map(function (f) {
      return "<dt>" + f[0] + "</dt>" + (f[1] === null ? '<dd class="none">not documented</dd>' : "<dd>" + f[1] + "</dd>");
    }).join("");
    var support = files.length > 1
      ? '<section class="panel"><h2>Files</h2><ul class="files">' + files.map(function (f) {
          var label = f.kind === "version" ? "Version: " + f.label : f.label;
          return '<li><a href="' + esc(githubUrl(f.path)) + '" target="_blank" rel="noopener">' + esc(fileName(f.path)) + "</a>" +
            '<span class="files__label"> · ' + esc(label) + "</span>" +
            (f.note ? '<div class="files__note">' + esc(f.note) + "</div>" : "") + "</li>";
        }).join("") + "</ul></section>"
      : "";

    app.innerHTML =
      '<a class="back" href="' + esc(lastHomeHash) + '">← All scripts</a>' +
      '<header class="detail-head">' +
      '<div class="detail-head__meta"><span class="card__cat"><span class="dot" style="--c:' + catColor(s.category) + '"></span>' +
      '<a href="#/?c=' + encodeURIComponent(s.category) + '" style="text-decoration:none">' + esc(catLabel(s.category)) + "</a></span>" + badgeHtml(s) +
      (s.tags.length ? s.tags.map(function (t) { return '<a class="tag" style="text-decoration:none" href="#/?q=' + encodeURIComponent(t) + '">' + esc(t) + "</a>"; }).join("") : "") +
      "</div>" +
      "<h1>" + esc(s.name) + "</h1>" +
      '<p class="lede">' + esc(s.summary) + "</p>" +
      '<div class="actions">' +
      (isPage(s.path) ? openHtml(s.path) : "") +
      '<button type="button" class="btn' + (isPage(s.path) ? "" : " btn--primary") + '" id="copyBtn">' + ICON.copy + "<span>Copy code</span></button>" +
      (s.bundle ? bundleHtml(s) : "") +
      '<a class="btn" id="dlBtn" href="' + esc(fileUrl(s.path)) + '" download="' + esc(file) + '">' + ICON.download + '<span id="dlLabel">Download ' + esc(file) + "</span></a>" +
      '<a class="btn" id="ghBtn" href="' + esc(githubUrl(s.path)) + '" target="_blank" rel="noopener">' + ICON.gh + "<span>View on GitHub</span></a>" + deleteHtml(s) +
      "</div></header>" +
      '<div class="detail-body"><div>' +
      '<section class="panel"><h2>Description</h2>' +
      (s.description ? "<p>" + esc(s.description) + "</p>" : '<p class="none">Not documented yet.</p>') + "</section>" +
      listPanel("Usage", s.usage, true) +
      listPanel("Inputs", s.inputs) +
      listPanel("Outputs", s.outputs) +
      "</div><aside>" +
      '<section class="panel"><h2>Details</h2><dl class="facts">' + facts + "</dl></section>" +
      listPanel("Requirements", s.requirements) +
      (s.warnings.length ? listPanel("Warnings and limitations", s.warnings, false, "panel--warn") : listPanel("Warnings and limitations", [])) +
      support +
      "</aside></div>" +
      '<section class="code" aria-label="Source code">' + tabs +
      '<div class="code__bar"><span class="code__file" id="codeFile">' + esc(file) + '</span><span class="code__info" id="codeInfo">loading…</span></div>' +
      '<div class="code__note" id="codeNote" hidden></div>' +
      '<div class="code__scroll" id="codeScroll"><div class="code__msg">Loading source…</div></div>' +
      "</section>";
    window.scrollTo(0, 0);

    var current = files[0];
    var copyBtn = document.getElementById("copyBtn");
    copyBtn.addEventListener("click", function () { copyCode(current.path, copyBtn); });

    function showFile(f) {
      current = f;
      var name = fileName(f.path);
      var ext = (name.match(/\.[^.]+$/) || [""])[0];
      document.getElementById("codeFile").textContent = name;
      document.getElementById("dlBtn").setAttribute("href", fileUrl(f.path));
      var openBtn = document.getElementById("openBtn");
      if (openBtn) { openBtn.hidden = !isPage(f.path); openBtn.setAttribute("href", fileUrl(f.path)); }
      document.getElementById("dlBtn").setAttribute("download", name);
      document.getElementById("dlLabel").textContent = "Download " + name;
      document.getElementById("ghBtn").setAttribute("href", githubUrl(f.path));
      var note = document.getElementById("codeNote");
      note.hidden = f.kind !== "version";
      note.textContent = f.kind === "version" ? "Version: " + f.label + (f.date ? " (" + fmtDate(f.date) + ")" : "") + (f.note ? ". " + f.note : "") : "";
      document.getElementById("codeInfo").textContent = "loading…";
      loadFile(f.path).then(function (loaded) {
        if (!document.getElementById("codeScroll") || parseHash().id !== s.id || current !== f) return;
        var text = loaded.text, bytes = loaded.bytes;
        var size = bytes < 1024 ? bytes + " B" : (bytes / 1024).toFixed(1) + " KB";
        copyBtn.disabled = text === null;
        if (text === null) {
          document.getElementById("codeInfo").textContent = size;
          document.getElementById("codeScroll").innerHTML = '<div class="code__msg">This file is not text, so it cannot be shown here. Use <b>Download ' + esc(name) + "</b> above.</div>";
          return;
        }
        var lines = text.split("\n").length - (text.endsWith("\n") ? 1 : 0);
        var nums = [];
        for (var i = 1; i <= Math.max(lines, 1); i++) nums.push(i);
        var lang = window.ShelfHighlight ? window.ShelfHighlight.highlight(text, ext) : esc(text);
        document.getElementById("codeInfo").textContent = plural(lines, "line") + " · " + size;
        document.getElementById("codeScroll").innerHTML =
          '<div class="code__grid"><pre class="code__gutter" aria-hidden="true">' + nums.join("\n") + "</pre>" +
          '<pre class="code__src" tabindex="0"><code id="codeText">' + lang + "</code></pre></div>";
      }).catch(function (e) {
        if (!document.getElementById("codeScroll") || current !== f) return;
        document.getElementById("codeInfo").textContent = "not loaded";
        document.getElementById("codeScroll").innerHTML = '<div class="code__msg">Could not load <code>' + esc(f.path) + "</code> (" + esc(e.message) +
          '). Try <a href="' + esc(githubUrl(f.path)) + '" target="_blank" rel="noopener">the file on GitHub</a>.</div>';
      });
    }

    var tabRow = document.querySelector(".file-tabs");
    if (tabRow) tabRow.addEventListener("click", function (e) {
      var b = e.target.closest("[data-file]");
      if (!b) return;
      tabRow.querySelectorAll(".file-tab").forEach(function (x) { x.setAttribute("aria-selected", String(x === b)); });
      showFile(files[+b.getAttribute("data-file")]);
    });
    showFile(current);
  }

  function copyCode(path, btn) {
    var label = btn.querySelector("span");
    var before = label.textContent === "" ? "" : "Copy code";       // on a row the label is only read aloud
    var reset = function () { setTimeout(function () { label.textContent = before; btn.classList.remove("is-done", "is-failed"); }, 1800); };
    loadFile(path).then(function (loaded) {
      if (loaded.text === null) throw new Error("not a text file");
      if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(loaded.text);
      throw new Error("clipboard unavailable");
    }).then(function () {
      label.textContent = "Copied";
      btn.classList.add("is-done");
      reset();
    }).catch(function () {
      var code = document.getElementById("codeText");
      if (code) {
        var r = document.createRange();
        r.selectNodeContents(code);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
        label.textContent = "Selected: press Ctrl+C";
      } else {
        label.textContent = "Copy failed";
        btn.classList.add("is-failed");
      }
      reset();
    });
  }

  // ---------- boot ----------
  function showError(title, html) {
    app.innerHTML = '<div class="notice notice--error"><h2>' + esc(title) + "</h2>" + html + "</div>";
  }

  function prepare(d) {
    data = d;
    (d.categories || []).forEach(function (c) { catById[c.id] = c; });
    scripts = (d.scripts || []).map(function (s) {
      var x = Object.assign({ tags: [], usage: [], inputs: [], outputs: [], warnings: [], requirements: [], supporting_files: [], versions: [] }, s);
      x._hay = norm([x.name, x.id, x.summary, x.description, catLabel(x.category), x.language, x.tags.join(" "),
        x.usage.join(" "), x.requirements.join(" "), x.inputs.join(" "), x.outputs.join(" "), fileName(x.path)].join("\n"));
      byId[x.id] = x;
      return x;
    });
    var repo = document.getElementById("repoLink");
    repo.href = githubUrl();
    repo.hidden = false;
    document.getElementById("footerRepo").innerHTML = 'Source: <a href="' + esc(githubUrl()) + '">' + esc(d.repository.owner + "/" + d.repository.name) + "</a>";
  }

  // header search: filters the list; typed on a script page, it goes back to the list
  var qBox = document.getElementById("q");
  qBox.addEventListener("input", function () {
    filters.q = qBox.value;
    if (document.getElementById("rows")) { syncHash(); updateHome(); }
    else location.hash = homeHash(filters);
  });
  qBox.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && qBox.value) { qBox.value = ""; qBox.dispatchEvent(new Event("input")); }
  });

  // "Skip to content": move the focus only. Following "#app" would change the address and leave the script page.
  document.querySelector(".skip").addEventListener("click", function (e) { e.preventDefault(); app.focus(); });

  document.addEventListener("keydown", function (e) {
    var t = e.target;
    if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) && !t.isContentEditable) {
      var q = document.getElementById("q");
      if (q) { e.preventDefault(); q.focus(); q.select(); }
    }
  });
  window.addEventListener("hashchange", function () {
    route();
    // a script page replaced the list: start keyboard and screen reader users at its top
    if (parseHash().view === "script") app.focus({ preventScroll: true });
  });

  if (location.protocol === "file:") {
    showError("Open this site through a web server",
      "<p>Browsers block loading the catalogue from a file opened directly. From the repository folder run:</p>" +
      "<p><code>python tools/build_site.py</code> then <code>python -m http.server -d _site 8000</code></p>" +
      "<p>and open <code>http://localhost:8000</code>.</p>");
    return;
  }

  fetch(CATALOGUE_URL, { cache: "no-cache" }).then(function (r) {
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }).then(function (d) {
    prepare(d);
    route();
  }).catch(function (e) {
    showError("The catalogue could not be loaded",
      "<p><code>" + esc(CATALOGUE_URL) + "</code> did not load (" + esc(e.message) + "). Reload the page; if it persists, check that the file exists and is valid JSON.</p>");
  });
})();
