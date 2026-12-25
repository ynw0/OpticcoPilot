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

// 保存已经显示的光路，不发起额外追迹。二维曲面描边由工作台 CSS
// 提供，单文件 SVG 必须把这些已显示属性带入，不能依赖页面样式表。
function layoutSvgSnapshot() {
  const source=$("layout"), clone=source.cloneNode(true);
  const box=source.viewBox.baseVal;
  const width=1440, height=Math.max(1,Math.round(width*box.height/box.width));
  clone.removeAttribute("id");
  clone.setAttribute("width",width);clone.setAttribute("height",height);
  const ns="http://www.w3.org/2000/svg";
  const title=document.createElementNS(ns,"title");
  title.textContent=lens.name+" · "+$("line").selectedOptions[0].text+" · "+
    [...$("legend").querySelectorAll("label")].filter(label=>label.querySelector("input")?.checked)
      .map(label=>label.textContent.trim()).join(" / ");
  clone.prepend(title);
  for(const el of clone.querySelectorAll("[data-surface]")){
    const original=source.querySelector('[data-surface="'+el.dataset.surface+'"]');
    const style=getComputedStyle(original);
    el.setAttribute("stroke",style.stroke);
    el.setAttribute("stroke-width",style.strokeWidth.replace(/px$/,""));
    el.removeAttribute("class");
  }
  // 使用与光路容器一致的底色，透明区也能在独立图片中清楚阅读。
  const background=document.createElementNS(ns,"rect");
  background.setAttribute("x",box.x);background.setAttribute("y",box.y);
  background.setAttribute("width",box.width);background.setAttribute("height",box.height);
  background.setAttribute("fill",getComputedStyle(source.closest(".drawing")).backgroundColor);
  title.after(background);
  return {blob:new Blob([new XMLSerializer().serializeToString(clone)],{type:"image/svg+xml;charset=utf-8"}),width,height};
}
function canvasLayoutBlob(canvas) {
  return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(Error("PNG 编码失败。")),"image/png"));
}
async function exportLayoutDrawing(format) {
  if(!lines[Number($("line").value)])throw Error("请先执行追迹，当前没有可导出的光路。");
  const spatial=$("layoutType").value==="space";
  const filename=(lens.name+"-"+$("line").selectedOptions[0].text+"-"+(spatial?"三维光路":"二维光路")).replace(/[\\/:*?"<>|]/g,"_");
  if(spatial){
    if(format!=="png")throw Error("当前三维 Canvas 仅支持 PNG。");
    saveBlob(await canvasLayoutBlob($("space")),filename+".png");
    return;
  }
  const {blob,width,height}=layoutSvgSnapshot();
  if(format==="svg"){saveBlob(blob,filename+".svg");return;}
  const url=URL.createObjectURL(blob);
  try{
    const im=new Image();im.src=url;await im.decode();
    const canvas=document.createElement("canvas");
    canvas.width=width;canvas.height=height;
    canvas.getContext("2d").drawImage(im,0,0);
    saveBlob(await canvasLayoutBlob(canvas),filename+".png");
  }finally{URL.revokeObjectURL(url);}
}
function setupSpace() {
  const canvas = $("space");
  $("exportLayoutSvg").onclick=()=>guard(()=>exportLayoutDrawing("svg"));
  $("exportLayoutPng").onclick=()=>guard(()=>exportLayoutDrawing("png"));
  $("layoutType").onchange = () => {
    if (!$("optics").hidden) openWindow("optics",$("layoutType").selectedOptions[0].text);
    const spatial = $("layoutType").value === "space";
    $("layout").style.display = spatial ? "none" : "block";
    canvas.hidden = !spatial;
    $("position").hidden = spatial;
    $("exportLayoutSvg").hidden=spatial;
    $("measureLayout").hidden=spatial;
    $("measurePrompt").hidden=spatial;
    $("layoutMeasurementDetails").hidden=spatial;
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
