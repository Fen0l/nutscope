"use strict";

const GRID_COLUMNS = 24;
const ROW_HEIGHT = 1;

function element(tag, text = "", className = "") {
  const made = document.createElement(tag);
  made.textContent = text;
  made.className = className;
  return made;
}

function counted(count, word) {
  return count === 1 ? `1 ${word}` : `${count} ${word}s`;
}

function chosenAreas(catalog, ticked) {
  return catalog.areas
    .map((area) => ({
      area,
      panels: area.panels.filter((panel, index) => ticked.has(`${area.key}:${index}`)),
    }))
    .filter((choice) => choice.panels.length > 0);
}

function placePanels(panels, top) {
  const placed = [];
  let x = 0;
  let y = top;
  let lineHeight = 0;
  for (const panel of panels) {
    const { w, h } = panel.gridPos;
    if (x + w > GRID_COLUMNS) {
      x = 0;
      y += lineHeight;
      lineHeight = 0;
    }
    placed.push({ ...panel, gridPos: { x, y, w, h } });
    x += w;
    lineHeight = Math.max(lineHeight, h);
  }
  return { placed, bottom: y + lineHeight };
}

function buildDashboard(catalog, choices, title, collapsed) {
  const panels = [];
  let y = 0;
  for (const choice of choices) {
    const row = {
      type: "row",
      title: choice.area.title,
      collapsed,
      gridPos: { x: 0, y, w: GRID_COLUMNS, h: ROW_HEIGHT },
      panels: [],
    };
    y += ROW_HEIGHT;
    const { placed, bottom } = placePanels(choice.panels, y);
    panels.push(row);
    if (collapsed) {
      row.panels = placed;
    } else {
      panels.push(...placed);
      y = bottom;
    }
  }

  let id = 0;
  for (const panel of panels) {
    panel.id = ++id;
    for (const inside of panel.panels || []) {
      inside.id = ++id;
    }
  }

  const variables = [catalog.variables.datasource, catalog.variables.pc];
  if (choices.some((choice) => choice.area.uses_cluster)) {
    variables.push(catalog.variables.cluster);
  }
  if (choices.some((choice) => choice.area.uses_vm)) {
    variables.push(catalog.variables.vm);
  }

  return {
    id: null,
    title,
    tags: catalog.settings.tags,
    time: catalog.settings.time,
    refresh: catalog.settings.refresh,
    schemaVersion: catalog.settings.schemaVersion,
    editable: true,
    templating: { list: variables },
    panels,
  };
}

function buildAlerts(catalog, choices) {
  const groups = choices.map((choice) => choice.area.alert_text);
  const note =
    "# Prometheus alert rules built on the nutscope website.\n" +
    "# The thresholds and durations are starting points, change them to fit the site.\n";
  return note + "groups:\n" + groups.join("") + catalog.exporter_alert_text;
}

function download(name, text, type) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

const SHOWCASE_DELAY = 5000;

function pictureOf(area) {
  return `screenshots/${area.key}.png`;
}

function pictureText(area) {
  return `The ${area.title} dashboard in Grafana`;
}

function makeViewer(areas) {
  const viewer = element("dialog", "", "viewer");
  const picture = element("img");
  const caption = element("p");
  const previous = element("button", "\u2190");
  const next = element("button", "\u2192");
  const close = element("button", "Close");
  previous.setAttribute("aria-label", "Previous dashboard");
  next.setAttribute("aria-label", "Next dashboard");
  const bar = element("div", "", "viewer-bar");
  bar.append(previous, caption, next, close);
  viewer.append(picture, bar);
  document.body.append(viewer);

  let current = 0;
  function show(index) {
    current = (index + areas.length) % areas.length;
    picture.src = pictureOf(areas[current]);
    picture.alt = pictureText(areas[current]);
    caption.textContent = `${areas[current].title}, ${current + 1} of ${areas.length}`;
  }
  previous.addEventListener("click", () => show(current - 1));
  next.addEventListener("click", () => show(current + 1));
  close.addEventListener("click", () => viewer.close());
  viewer.addEventListener("click", (event) => {
    if (event.target === viewer) {
      viewer.close();
    }
  });
  viewer.addEventListener("keydown", (event) => {
    if (event.key === "ArrowLeft") {
      show(current - 1);
    }
    if (event.key === "ArrowRight") {
      show(current + 1);
    }
  });

  return (index) => {
    show(index);
    viewer.showModal();
  };
}

function drawShowcase(areas, showcase) {
  const title = showcase.querySelector(".dash-title");
  const stage = showcase.querySelector(".stage");
  const marks = showcase.querySelector(".marks");
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const openViewer = makeViewer(areas);
  let current = 0;
  let timer;

  function wait() {
    clearTimeout(timer);
    if (!still) {
      timer = setTimeout(() => show(current + 1), SHOWCASE_DELAY);
    }
  }

  function show(index) {
    current = (index + areas.length) % areas.length;
    const picture = element("img");
    picture.alt = pictureText(areas[current]);
    picture.addEventListener("load", () => {
      const before = [...stage.children];
      stage.append(picture);
      setTimeout(() => before.forEach((old) => old.remove()), 900);
      title.textContent = `Nutanix / ${areas[current].title}`;
      [...marks.children].forEach((mark, place) => {
        mark.classList.toggle("on", place === current);
      });
      wait();
    });
    picture.addEventListener("error", wait);
    picture.src = pictureOf(areas[current]);
  }

  areas.forEach((area, index) => {
    const mark = element("button");
    mark.setAttribute("aria-label", `Show the ${area.title} dashboard`);
    mark.addEventListener("click", () => show(index));
    marks.append(mark);
  });
  stage.addEventListener("click", () => openViewer(current));
  showcase.addEventListener("mouseenter", () => clearTimeout(timer));
  showcase.addEventListener("mouseleave", wait);

  showcase.hidden = false;
  show(Math.max(0, areas.findIndex((area) => area.key === "overview")));
}

function drawFigures(catalog) {
  const panels = catalog.areas.reduce((sum, area) => sum + area.panels.length, 0);
  const areaRules = catalog.areas.reduce((sum, area) => sum + area.alert_names.length, 0);
  const exporterRules = (catalog.exporter_alert_text.match(/- alert: /g) || []).length;
  document.querySelector("#figure-areas").textContent = catalog.areas.length;
  document.querySelector("#figure-panels").textContent = panels;
  document.querySelector("#figure-rules").textContent = areaRules + exporterRules;
}

function drawCoverage(catalog, coverage) {
  drawFigures(catalog);
  for (const area of catalog.areas) {
    const box = element("a");
    box.href = "dashboards.html";
    const panels = counted(area.panels.length, "panel");
    const rules = counted(area.alert_names.length, "alert rule");
    box.append(element("b", area.title), element("span", panels), element("span", rules));
    coverage.append(box);
  }
}

function list(texts) {
  const made = element("ul");
  for (const text of texts) {
    made.append(element("li", text));
  }
  return made;
}

function drawCards(catalog, cards) {
  const pictured = catalog.areas.filter((area) => area.screenshot);
  const openViewer = makeViewer(pictured);
  for (const area of catalog.areas) {
    const card = element("div", "", "card");
    card.append(element("h2", area.title));
    if (area.screenshot) {
      const shot = element("button", "", "shot");
      const picture = element("img");
      picture.src = pictureOf(area);
      picture.alt = pictureText(area);
      picture.loading = "lazy";
      shot.append(picture);
      shot.addEventListener("click", () => openViewer(pictured.indexOf(area)));
      card.append(shot);
    } else {
      const sketch = element("div", "", "sketch");
      sketch.setAttribute("aria-hidden", "true");
      drawSketch(sketch, area.panels);
      card.append(sketch);
    }
    card.append(element("h3", counted(area.panels.length, "panel")));
    card.append(list(area.panels.map((panel) => panel.title)));
    card.append(element("h3", counted(area.alert_names.length, "alert rule")));
    card.append(list(area.alert_names));

    const buttons = element("div", "", "buttons");
    const dashboard = element("a", "Dashboard (JSON)", "button");
    dashboard.href = `dashboards/${area.key}.json`;
    dashboard.download = "";
    buttons.append(dashboard);
    if (area.alert_names.length > 0) {
      const alerts = element("a", "Alert rules (YAML)", "button second");
      alerts.href = `alerts/${area.key}.yaml`;
      alerts.download = "";
      buttons.append(alerts);
    }
    card.append(buttons);
    cards.append(card);
  }
}

function drawSketch(sketch, panels) {
  sketch.replaceChildren();
  for (const panel of panels) {
    const box = element("div", "", panel.type === "row" ? "row" : "");
    const { x, y, w, h } = panel.gridPos;
    box.style.gridColumn = `${x + 1} / span ${w}`;
    box.style.gridRow = `${y + 1} / span ${h}`;
    box.title = panel.title;
    sketch.append(box);
  }
}

function drawPreview(preview, choices, collapsed, shown) {
  const before = new Set(shown);
  shown.clear();
  preview.replaceChildren();
  let y = 0;
  for (const choice of choices) {
    const title = element("div", choice.area.title, "section");
    title.style.gridRow = `${y + 1}`;
    preview.append(title);
    y += ROW_HEIGHT;
    if (collapsed) {
      continue;
    }
    const { placed, bottom } = placePanels(choice.panels, y);
    placed.forEach((panel, index) => {
      const source = `screenshots/panels/${choice.area.key}-${choice.panels[index].id}.png`;
      const picture = element("img", "", before.has(source) ? "" : "new");
      picture.src = source;
      picture.alt = panel.title;
      picture.title = panel.title;
      picture.style.gridColumn = `${panel.gridPos.x + 1} / span ${panel.gridPos.w}`;
      picture.style.gridRow = `${panel.gridPos.y + 1} / span ${panel.gridPos.h}`;
      picture.addEventListener("error", () => {
        const box = element("div", panel.title, "blank");
        box.style.gridColumn = picture.style.gridColumn;
        box.style.gridRow = picture.style.gridRow;
        picture.replaceWith(box);
      });
      shown.add(source);
      preview.append(picture);
    });
    y = bottom;
  }
}

function makeLargePreview() {
  const viewer = element("dialog", "", "viewer");
  const frame = element("div", "", "preview-frame");
  const preview = element("div", "", "preview");
  const close = element("button", "Close");
  const bar = element("div", "", "viewer-bar");
  const caption = element("p");
  bar.append(caption, close);
  frame.append(preview);
  viewer.append(frame, bar);
  document.body.append(viewer);
  close.addEventListener("click", () => viewer.close());
  viewer.addEventListener("click", (event) => {
    if (event.target === viewer) {
      viewer.close();
    }
  });
  return (choices, collapsed, title) => {
    caption.textContent = title;
    drawPreview(preview, choices, collapsed, new Set());
    viewer.showModal();
  };
}

function drawInstall(install) {
  const buttons = [...install.querySelectorAll(".tabs button")];
  const ways = [...install.querySelectorAll(".way")];
  function show(name) {
    for (const button of buttons) {
      button.classList.toggle("on", button.dataset.way === name);
    }
    for (const way of ways) {
      way.hidden = way.dataset.way !== name;
    }
  }
  for (const button of buttons) {
    button.addEventListener("click", () => show(button.dataset.way));
  }
  install.querySelector(".tabs").hidden = false;
  install.classList.add("tabbed");
  show(buttons[0].dataset.way);
}

function drawBuilder(catalog, builder) {
  const ticked = new Set();
  const title = builder.querySelector("#title");
  const layout = builder.querySelector("#layout");
  const summary = builder.querySelector("#summary");
  const preview = builder.querySelector("#preview");
  const empty = builder.querySelector("#empty");
  const enlarge = builder.querySelector("#enlarge");
  const shown = new Set();
  const openLargePreview = makeLargePreview();
  const dashboardButton = builder.querySelector("#download-dashboard");
  const alertsButton = builder.querySelector("#download-alerts");
  const views = [];
  const pictured = catalog.areas.filter((area) => area.screenshot);
  const openViewer = makeViewer(pictured);

  function refresh() {
    for (const view of views) {
      const on = view.panelBoxes.filter((box) => box.checked).length;
      view.areaBox.checked = on === view.panelBoxes.length;
      view.areaBox.indeterminate = on > 0 && on < view.panelBoxes.length;
      view.count.textContent = `${on} of ${counted(view.panelBoxes.length, "panel")}`;
    }
    const choices = chosenAreas(catalog, ticked);
    const panels = choices.reduce((sum, choice) => sum + choice.panels.length, 0);
    summary.textContent =
      panels === 0
        ? "Nothing ticked yet."
        : `${counted(panels, "panel")} from ${counted(choices.length, "area")}`;
    drawPreview(preview, choices, layout.value === "collapsed", shown);
    empty.hidden = panels > 0;
    enlarge.hidden = panels === 0;
    dashboardButton.disabled = panels === 0;
    alertsButton.disabled = panels === 0;
  }

  function tick(key, index, on) {
    if (on) {
      ticked.add(`${key}:${index}`);
    } else {
      ticked.delete(`${key}:${index}`);
    }
  }

  for (const area of catalog.areas) {
    const block = element("div", "", "area");
    const head = element("div", "", "area-head");
    const areaLabel = element("label");
    const areaBox = element("input");
    areaBox.type = "checkbox";
    areaLabel.append(areaBox, ` ${area.title}`);
    const count = element("span", "", "count");
    const toggle = element("button", "Show panels");
    toggle.setAttribute("aria-label", `Show or hide the panels of ${area.title}`);
    head.append(areaLabel, count, toggle);
    if (area.screenshot) {
      const thumb = element("button", "", "thumb");
      thumb.setAttribute("aria-label", `Show the ${area.title} dashboard large`);
      const small = element("img");
      small.src = pictureOf(area);
      small.alt = "";
      small.loading = "lazy";
      const preview = small.cloneNode();
      preview.className = "preview";
      thumb.append(small, preview);
      thumb.addEventListener("click", () => openViewer(pictured.indexOf(area)));
      head.prepend(thumb);
    }
    block.style.animationDelay = `${views.length * 40}ms`;

    const panelsBlock = element("div", "", "panels");
    panelsBlock.hidden = true;
    const panelBoxes = area.panels.map((panel, index) => {
      const label = element("label");
      const box = element("input");
      box.type = "checkbox";
      box.addEventListener("change", () => {
        tick(area.key, index, box.checked);
        refresh();
      });
      label.append(box, ` ${panel.title}`);
      panelsBlock.append(label);
      return box;
    });

    areaBox.addEventListener("change", () => {
      panelBoxes.forEach((box, index) => {
        box.checked = areaBox.checked;
        tick(area.key, index, areaBox.checked);
      });
      panelsBlock.hidden = !areaBox.checked;
      toggle.textContent = panelsBlock.hidden ? "Show panels" : "Hide panels";
      refresh();
    });
    toggle.addEventListener("click", () => {
      panelsBlock.hidden = !panelsBlock.hidden;
      toggle.textContent = panelsBlock.hidden ? "Show panels" : "Hide panels";
    });

    block.append(head, panelsBlock);
    builder.querySelector("#areas").append(block);
    views.push({ areaBox, count, panelBoxes });
  }

  layout.addEventListener("change", refresh);
  enlarge.addEventListener("click", () => {
    const name = title.value.trim() || "Nutanix / My dashboard";
    openLargePreview(chosenAreas(catalog, ticked), layout.value === "collapsed", name);
  });
  dashboardButton.addEventListener("click", () => {
    const choices = chosenAreas(catalog, ticked);
    const name = title.value.trim() || "Nutanix / My dashboard";
    const dashboard = buildDashboard(catalog, choices, name, layout.value === "collapsed");
    download("nutscope-dashboard.json", JSON.stringify(dashboard, null, 2), "application/json");
  });
  alertsButton.addEventListener("click", () => {
    const choices = chosenAreas(catalog, ticked);
    download("nutscope-alerts.yaml", buildAlerts(catalog, choices), "text/yaml");
  });

  builder.hidden = false;
  refresh();
}

async function start() {
  const coverage = document.querySelector("#coverage");
  const showcase = document.querySelector("#showcase");
  const cards = document.querySelector("#cards");
  const builder = document.querySelector("#builder");
  const message = document.querySelector("#message");
  const install = document.querySelector("#install");
  if (install) {
    drawInstall(install);
  }
  let catalog;
  try {
    const reply = await fetch("catalog.json");
    if (!reply.ok) {
      throw new Error(`catalog.json answered ${reply.status}`);
    }
    catalog = await reply.json();
  } catch (error) {
    if (message) {
      message.textContent = "The list of dashboards could not be loaded.";
    }
    return;
  }
  for (const place of document.querySelectorAll(".source")) {
    place.textContent = catalog.source;
  }
  for (const place of document.querySelectorAll(".registry")) {
    place.textContent = catalog.registry;
  }
  const pictured = catalog.areas.filter((area) => area.screenshot);
  if (showcase && pictured.length > 0) {
    drawShowcase(pictured, showcase);
  }
  if (coverage) {
    drawCoverage(catalog, coverage);
  }
  if (cards) {
    drawCards(catalog, cards);
  }
  if (builder) {
    drawBuilder(catalog, builder);
  }
}

start();
