"use strict";
function render() {
  const i = +$("line").value || 0,
    L = lines[i];
  if (!L) return;
  const fs = L.fields,
    total = lens.surfaces.reduce((n, s) => n + s.gap, 0);
  $("stats").innerHTML = [
    ["有效焦距", fmt(L.efl_mm)],
    ["后焦距", fmt(L.bfl_mm)],
    ["名义 F/#", fmt(Math.abs(L.efl_mm) / L.epd_mm, 2)],
    ["入瞳 mm", fmt(L.epd_mm)],
    ["总长", fmt(total, 2)],
  ]
    .map(([a, b]) => "<div>" + a + "<b>" + b + "</b></div>")
    .join("");
  const contours = L.profiles_mm;
  if (!$("space").hidden) drawSpace();
  const all = [
    ...contours.flat(),
    ...fs.flatMap((f) => f.paths.flat()),
    [total, 0],
  ];
  const min = Math.min(...all.map((p) => p[0])),
    h = Math.max(...all.map((p) => Math.abs(p[1]))),
    max = Math.max(...all.map((p) => p[0]));
  const sc = Math.min(650 / (max - min), 294 / h / 2),
    X = (v) => 360 + (v - (max + min) / 2) * sc,
    Y = (v) => 170 - v * sc;
  Object.assign(viewport, {sc, originZ:X(0), originY:Y(0)});
  const poly = (ps) => ps.map(([x, y]) => X(x) + "," + Y(y)).join(" ");
  let svg = '<path d="M10 170H710" stroke="#a1b4bf" stroke-dasharray="5 4"/>';
  lens.surfaces.forEach((s, j) => {
    if (L.indices[j] > 1 && contours[j + 1])
      svg +=
        '<polygon fill="#267f9c" fill-opacity=".27" stroke="#649cb4" points="' +
        poly([...contours[j], ...contours[j + 1].slice().reverse()]) +
        '"/>';
    svg += '<polyline data-surface="' + j + '" fill="none" points="' + poly(contours[j]) + '"><title>面 ' + (j+1) + '</title></polyline>';
    if (s.stop) {
      const x = X(contours[j][40][0]);
      for (const sign of [-1, 1])
        svg +=
          '<path stroke="#925d17" stroke-width="4" d="M' +
          x +
          " " +
          Y(sign * s.clear) +
          " v" +
          -sign * 15 +
          '"/>';
    }
  });
  fs.forEach((f, j) => {
    if (hiddenFields.has(j)) return;
    for (const p of f.paths) {
      svg +=
        '<polyline points="' +
        poly(p) +
        '" pointer-events="none" fill="none" stroke="' +
        palette(j) +
        '" stroke-width="1.2" opacity=".8"/>';
    }
  });
  $("layout").innerHTML =
    svg +
    '<path stroke="#486175" stroke-width="3" d="M' +
    X(total) +
    ' 30 V310"/>';
  highlight();
  $("legend").replaceChildren(...fs.map((f, j) => {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = !hiddenFields.has(j);
    input.onchange = () => {
      if (input.checked) hiddenFields.delete(j);
      else hiddenFields.add(j);
      render();
    };
    label.style.color = palette(j);
    label.append(input, " F" + (j+1) + " · " + f.field_deg + "°");
    return label;
  }));
  $("quality").replaceChildren();
  $("mtftitle").textContent = fs[0].mtf.T.at_lp_mm + " lp/mm";
  fs.forEach((f, j) => {
    const tr = $("quality").insertRow();
    for (const v of [
      f.field_deg + "°",
      f.arrived + " / " + f.launched,
      fmt(f.mean_intensity * 100, 2) + "%",
      fmt(f.rms_um, 2),
      fmt(f.ee80_um, 2),
      fmt(f.distortion_pct, 4),
      fmt(f.mtf.T.value),
      fmt(f.mtf.S.value),
    ])
      tr.insertCell().textContent = v;
    tr.cells[0].style.color = palette(j);
  });
  plots(fs);
}
function plots(fs) {
  const a = $("spots").getContext("2d"),
    b = $("mtf").getContext("2d");
  for (const c of [a, b]) {
    c.clearRect(0, 0, 560, 300);
    c.font = "21px sans-serif";
    c.fillStyle = "#4c687d";
    c.strokeStyle = "#d6e0e9";
  }
  let r = 1;
  for (const f of fs)
    for (const [x, y] of f.spots_um) r = Math.max(r, Math.abs(x), Math.abs(y));
  const width = 550 / fs.length,
    scale = Math.min(105, width * 0.47) / r;
  fs.forEach((f, i) => {
    let center = 5 + width * (i + 0.5);
    a.fillStyle = palette(i);
    a.textAlign = "center";
    a.fillText(f.field_deg + "°", center, 28);
    for (const [x, y] of f.spots_um)
      a.fillRect(center + x * scale - 1.4, 149 - y * scale - 1.4, 3, 3);
  });
  a.fillStyle = "#536b81";
  a.fillText("±" + fmt(r, 1) + " μm", 280, 288);
  const max = Math.max(100, fs[0].mtf.T.at_lp_mm * 1.25);
  for (let i = 0; i <= 4; i++) {
    b.fillText(fmt(i / 4, 2), 0, 260 - i * 58);
    b.beginPath();
    b.moveTo(52, 252 - i * 58);
    b.lineTo(526, 252 - i * 58);
    b.stroke();
    b.fillText(fmt((max * i) / 4, 0), 50 + 114 * i, 285);
  }
  b.save();
  b.beginPath();
  b.rect(52, 10, 474, 245);
  b.clip();
  fs.forEach((f, j) => {
    for (const key of ["T", "S"]) {
      const curve = f.mtf[key];
      b.strokeStyle = palette(j);
      b.lineWidth = 3;
      b.setLineDash(key === "T" ? [] : [9, 7]);
      b.beginPath();
      curve.frequency.forEach((x, i) =>
        b.lineTo(52 + (474 * x) / max, 252 - 232 * curve.modulation[i]),
      );
      b.stroke();
    }
  });
  b.restore();
}
