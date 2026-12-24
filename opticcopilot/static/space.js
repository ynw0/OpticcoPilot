"use strict";

// 绕光轴旋转截面生成曲面线框，投影只改变观察方向。
const camera = { yaw: -0.54, pitch: 0.31, scale: 1 };

function drawSpace() {
  const canvas = $("space");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const line = lines[Number($("line").value)];
  if (!line) return;
  const length = lens.surfaces.reduce((sum, s) => sum + s.gap, 0);
  const radius = Math.max(...lens.surfaces.map(s => s.clear),
    ...line.fields.map(f => Math.abs(f.image_height_mm)));
  const launches = line.fields.flatMap(f => f.rays_xyz_mm.map(r => r[0]));
  const first = Math.min(0, ...launches.map(p => p[2]));
  const height = Math.max(radius, ...launches.map(p => Math.hypot(p[0],p[1])));
  const scale = Math.min(1170 / (length-first), 280 / height) * camera.scale;
  const cy = Math.cos(camera.yaw), sy = Math.sin(camera.yaw);
  const cp = Math.cos(camera.pitch), sp = Math.sin(camera.pitch);
  function project([x, y, z]) {
    z -= (length + first) / 2;
    const u = cy * z - sy * x;
    const v = cp * y + sp * (sy * z + cy * x);
    return [720 + scale * u, 340 - scale * v];
  }
  function path(points, color, width) {
    ctx.beginPath();
    for (const p of points) ctx.lineTo(...project(p));
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
  }
  const ring = (z, r) => Array.from({length:97}, (_, i) => {
    const a = 2 * Math.PI * i / 96;
    return [Math.cos(a) * r, Math.sin(a) * r, z];
  });
  path([[0,0,0],[0,0,length]], "#728899", 1.8);
  line.profiles_mm.forEach((profile, index) => {
    const stop = lens.surfaces[index].stop;
    for (let j = 0; j < 8; j++) {
      const a = Math.PI * j / 8;
      path(profile.map(([z, h]) => [h * Math.cos(a), h * Math.sin(a), z]),
        "#3b87b68f", 1);
    }
    path(ring(...profile.at(-1)), stop ? "#efb166" : "#267c9f", stop ? 5 : 2);
  });
  for (const [i, field] of line.fields.entries()) {
    if (hiddenFields.has(i)) continue;
    for (const ray of field.rays_xyz_mm) path(ray, palette(i) + "85", 1.7);
  }
  ctx.font = "22px Segoe UI, sans-serif";
  ctx.fillStyle = "#597389";
  ctx.fillText("拖动旋转 · 滚轮缩放 · 双击复位", 24, 650);
}

function setupSpace() {
  const canvas = $("space");
  $("layoutType").onchange = () => {
    if (!$("optics").hidden) openWindow("optics",$("layoutType").selectedOptions[0].text);
    const spatial = $("layoutType").value === "space";
    $("layout").style.display = spatial ? "none" : "block";
    canvas.hidden = !spatial;
    $("position").hidden = spatial;
    if (spatial) drawSpace();
  };
  canvas.onpointerdown = e => canvas.setPointerCapture(e.pointerId);
  canvas.onpointermove = e => {
    if (!canvas.hasPointerCapture(e.pointerId)) return;
    camera.yaw += e.movementX * 0.009;
    camera.pitch += e.movementY * 0.009;
    drawSpace();
  };
  canvas.onwheel = e => {
    e.preventDefault();
    camera.scale = Math.max(0.15, Math.min(12, camera.scale * Math.exp(-e.deltaY * 0.001)));
    drawSpace();
  };
  canvas.ondblclick = () => {
    Object.assign(camera, {yaw: -0.54, pitch: 0.31, scale: 1});
    drawSpace();
  };
}
