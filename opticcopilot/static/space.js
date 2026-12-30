"use strict";

// 绕光轴旋转截面生成曲面线框，投影只改变观察方向。
const camera = { yaw: -0.54, pitch: 0.31, scale: 1 };
const spaceViews={
  default:{yaw:-0.54,pitch:0.31},
  meridional:{yaw:0,pitch:0},         // 沿 X 方向观察 Z/Y 面
  sagittal:{yaw:0,pitch:Math.PI/2},   // 沿 Y 方向观察 Z/X 面
  axial:{yaw:-Math.PI/2,pitch:0},     // 沿 Z 方向观察 X/Y 面
  isometric:{yaw:-Math.PI/4,pitch:Math.atan(1/Math.sqrt(2))},
};
const spaceInspection={active:false,line:null,selected:null,candidates:[],displayed:[]};

function spaceRayCaption(ray) {
  return "F"+(ray.fieldIndex+1)+" · "+ray.field.field_deg+"° · 光线记录 "+(ray.rayIndex+1);
}
function showSpaceRay() {
  const state=spaceInspection, panel=$("spaceRayRows");
  const chooser=$("spaceRayCandidates");
  chooser.replaceChildren(...state.candidates.map((ray,i)=>new Option(spaceRayCaption(ray),String(i))));
  chooser.hidden=state.candidates.length<2;
  if(state.selected)chooser.value=String(state.candidates.indexOf(state.selected));
  $("pickSpaceRay").textContent=state.active?"退出光线选取":"选取光线";
  $("pickSpaceRay").setAttribute("aria-pressed",state.active);
  $("spaceRayPrompt").textContent=state.active?"点击已显示的光线；拖动仍可旋转。":"";
  panel.replaceChildren();
  $("spaceRaySummary").textContent=state.selected?
    state.line.wavelength_nm+" nm · "+spaceRayCaption(state.selected):"所选光线记录（未选择）";
  if(!state.selected)return;
  const selected=state.selected;
  panel.append("当前记录仅为引擎返回的通过光线样本，首点可能按显示距离裁切；点序号不推断面号。");
  const rows=selected.points.map(([x,y,z],i)=>[i+1,x,y,z,i===0?"显示起点":""]);
  analysisTable(["记录点序号","X mm","Y mm","Z mm","备注"],rows,panel);
  const wave=state.line.wavelength_nm, angle=selected.field.field_deg, ordinal=selected.rayIndex+1;
  panel.append(control("导出该光线 CSV",()=>saveTableCsv("三维光线记录",
    ["波长 nm","视场 °","光线记录序号","记录点序号","X mm","Y mm","Z mm","备注"],
    rows.map(row=>[wave,angle,ordinal,...row]))));
}
function resetSpaceRayInspection(line=null) {
  Object.assign(spaceInspection,{line,selected:null,candidates:[],displayed:[]});
  showSpaceRay();
}
function syncSpaceRayInspection(line) {
  const state=spaceInspection;
  if(state.line!==line){resetSpaceRayInspection(line);return;}
  const selectedBefore=state.selected, countBefore=state.candidates.length;
  state.candidates=state.candidates.filter(ray=>!hiddenFields.has(ray.fieldIndex));
  if(state.selected&&hiddenFields.has(state.selected.fieldIndex))state.selected=null;
  if(selectedBefore!==state.selected||countBefore!==state.candidates.length)showSpaceRay();
}
function pickSpaceRay(event) {
  const state=spaceInspection,canvas=$("space"),r=canvas.getBoundingClientRect();
  if(!r.width||!r.height)return;
  const px=event.clientX-r.left,py=event.clientY-r.top;
  function distance(points){
    let nearest=Infinity;
    for(let i=0;i<points.length;i++){
      const a=points[i],b=points[i+1]??a;
      const x=a[0]*r.width/canvas.width,y=a[1]*r.height/canvas.height;
      const dx=(b[0]-a[0])*r.width/canvas.width,dy=(b[1]-a[1])*r.height/canvas.height;
      const d2=dx*dx+dy*dy;
      const t=d2?Math.max(0,Math.min(1,((px-x)*dx+(py-y)*dy)/d2)):0;
      nearest=Math.min(nearest,Math.hypot(px-x-t*dx,py-y-t*dy));
    }
    return nearest;
  }
  state.candidates=state.displayed.map(ray=>({ray,d:distance(ray.projected)}))
    .filter(hit=>hit.d<=9).sort((a,b)=>a.d-b.d).map(hit=>hit.ray);
  state.selected=state.candidates[0]??null;
  showSpaceRay();drawSpace();
  if(state.selected)$("spaceRayDetails").open=true;
  else $("spaceRayPrompt").textContent="附近没有显示的光线；请放大或调整视角后再选。";
}

function drawSpace() {
  const canvas = $("space");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const line = lines[Number($("line").value)]??null;
  syncSpaceRayInspection(line);
  spaceInspection.displayed=[];
  if (!line) return;
  const imageZ = line.frames?.at(-1)?.origin_mm?.[2];
  const length = Number.isFinite(imageZ) ? imageZ : lens.surfaces.reduce((sum, s) => sum + s.gap, 0);
  const localSag = (s, h) => {
    const r2 = h * h;
    let d = r2 * r2 * ((s.a4 ?? 0) + r2 * ((s.a6 ?? 0) + r2 * ((s.a8 ?? 0) + r2 * (s.a10 ?? 0))));
    d += Math.abs(h) ** 3 * ((s.a3 ?? 0) + r2 * ((s.a5 ?? 0) + r2 * ((s.a7 ?? 0) + r2 * (s.a9 ?? 0))));
    if (s.radius == null) return d;
    return d + (r2 / s.radius) / (1 + Math.sqrt(Math.max(0, 1 - (1 + (s.conic ?? 0)) * (h / s.radius) ** 2)));
  };
  const toGlobal = (frame, [x, y, z]) => {
    const o = frame.origin_mm, R = frame.rotation;
    return [
      o[0] + R[0][0]*x + R[0][1]*y + R[0][2]*z,
      o[1] + R[1][0]*x + R[1][1]*y + R[1][2]*z,
      o[2] + R[2][0]*x + R[2][1]*y + R[2][2]*z,
    ];
  };
  // 环曲面沿各方位使用引擎采样的局部矢高。机械外缘沿相同方位接平边。
  const meshPoint=(index,j,k,radius)=>{
    const grid=line.toroidal_sag_mm[index+1], a=2*Math.PI*j/(grid.length-1);
    const r=radius??lens.surfaces[index].clear*k/(grid[j].length-1);
    return toGlobal(line.frames[index],[r*Math.cos(a),r*Math.sin(a),grid[j].at(k)]);
  };
  const samplePoints = [[0, 0, 0]];
  for (const fr of line.frames ?? []) samplePoints.push(fr.origin_mm);
  for (const field of line.fields) {
    for (const ray of field.rays_xyz_mm) {
      for (const p of ray) samplePoints.push(p);
    }
  }
  const elems = layoutElements(line);
  const mechRadii = effectiveMechArray(line, elems);
  const elemMember = new Set(elems.flatMap(e => e.surfaces));
  line.profiles_mm.forEach((profile, index) => {
    const s = lens.surfaces[index];
    if (!profile?.length || s.surface_type === "coordinate_break") return;
    const mechR = elemMember.has(index + 1) ? (mechRadii[index] ?? s.clear) : s.clear;
    const grid=line.toroidal_sag_mm?.[index+1];
    if(grid){
      grid.forEach((row,j)=>{
        samplePoints.push(meshPoint(index,j,-1,mechR));
        row.forEach((_,k)=>samplePoints.push(meshPoint(index,j,k)));
      });
      return;
    }
    const frame = line.frames?.[index];
    if (frame && line.coaxial === false) {
      const edgeZ = localSag(s, s.clear);
      for (const [lx, ly] of [[mechR,0],[-mechR,0],[0,mechR],[0,-mechR]])
        samplePoints.push(toGlobal(frame, [lx, ly, edgeZ]));
    } else {
      for (const [z] of [profile[0], profile.at(-1)]) {
        samplePoints.push([-mechR, -mechR, z], [mechR, mechR, z]);
      }
    }
  });
  let xMin = Infinity, xMax = -Infinity, yMin = Infinity, yMax = -Infinity, zMin = Infinity, zMax = -Infinity;
  for (const [x, y, z] of samplePoints) {
    if (x < xMin) xMin = x; if (x > xMax) xMax = x;
    if (y < yMin) yMin = y; if (y > yMax) yMax = y;
    if (z < zMin) zMin = z; if (z > zMax) zMax = z;
  }
  const cx = (xMin + xMax) / 2, cyMid = (yMin + yMax) / 2, cz = (zMin + zMax) / 2;
  const rx = Math.max(1e-3, (xMax - xMin) / 2);
  const ry = Math.max(1e-3, (yMax - yMin) / 2);
  const rz = Math.max(1e-3, (zMax - zMin) / 2);
  const cy = Math.cos(camera.yaw), sy = Math.sin(camera.yaw);
  const cp = Math.cos(camera.pitch), sp = Math.sin(camera.pitch);
  // 按当前观察方向拟合三维包围盒投影范围；兼容反射折返与任意三维折叠光路。
  const uBound = Math.max(1e-3, Math.abs(cy) * rz + Math.abs(sy) * rx);
  const vBound = Math.max(1e-3, Math.abs(cp) * ry + Math.abs(sp * sy) * rz + Math.abs(sp * cy) * rx);
  const scale = Math.min(585 / uBound, 280 / vBound) * camera.scale;
  function project([x, y, z]) {
    const dx = x - cx, dy = y - cyMid, dz = z - cz;
    const u = cy * dz - sy * dx;
    const v = cp * dy + sp * (sy * dz + cy * dx);
    return [720 + scale * u, 340 - scale * v];
  }
  function path(points, color, width) {
    ctx.beginPath();
    for (const p of points) ctx.lineTo(...project(p));
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
  }
  const cut=$("spaceCut").value;
  // 圆周上只显示指定扇区；曲面半径/矢高取自返回的正半轴截面样点。
  // 剖切不改变处方、光线、有效光瞳或物理遮挡。
  const range=cut==="half"?[Math.PI/2,3*Math.PI/2]:
    cut==="quarter"?[Math.PI/4,7*Math.PI/4]:[0,2*Math.PI];
  const ring = (z, r) => Array.from({length:97}, (_, i) => {
    const a=range[0]+(range[1]-range[0])*i/96;
    return [Math.cos(a) * r, Math.sin(a) * r, z];
  });
  const axisPoints = line.frames?.length >= 2 ? line.frames.map(fr => fr.origin_mm) : [[0,0,0],[0,0,length]];
  path(axisPoints, "#728899", 1.8);
  line.profiles_mm.forEach((profile, index) => {
    const s = lens.surfaces[index];
    if (!profile?.length || s.surface_type === "coordinate_break") return;
    const stop = s.stop;
    const mirror = isMirrorSurface(s);
    const frame = line.frames?.[index];
    const mechR = elemMember.has(index + 1) ? (mechRadii[index] ?? s.clear) : s.clear;
    const hasBevel = Number.isFinite(mechR) && mechR > s.clear + 1e-6;
    const wire = mirror ? "#2f4e639e" : "#3b87b68f";
    const cutEdge = mirror ? "#1d3d52" : "#42677e";
    const rim = stop ? "#efb166" : mirror ? "#1d3d52" : "#267c9f";
    const rimWidth = stop ? 5 : mirror ? 3.2 : 2;
    const grid=line.toroidal_sag_mm?.[index+1];
    if(grid){
      const [lo,hi]=range.map(a=>Math.round(a*(grid.length-1)/(2*Math.PI)));
      const angles=Array.from({length:hi-lo+1},(_,k)=>lo+k);
      for(let j=lo;j<=hi;j+=6){
        const boundary=cut!=="full" && (j===lo||j===hi);
        path(grid[j].map((_,k)=>meshPoint(index,j,k)),boundary?cutEdge:wire,boundary?2.8:1);
        if(hasBevel)path([meshPoint(index,j,-1),meshPoint(index,j,-1,mechR)],wire,1);
      }
      path(angles.map(j=>meshPoint(index,j,-1)),rim,rimWidth);
      if(hasBevel)path(angles.map(j=>meshPoint(index,j,-1,mechR)),"#35657d",1.8);
      return;
    }
    const edgePoint = (r, a, z) => frame && line.coaxial === false
      ? toGlobal(frame, [Math.cos(a) * r, Math.sin(a) * r, z])
      : [Math.cos(a) * r, Math.sin(a) * r, z];
    if (frame && line.coaxial === false) {
      const hs = Array.from({length: 41}, (_, k) => s.clear * (cut === "full" ? (-1 + 2*k/40) : (k/40)));
      const count = cut === "full" ? 8 : cut === "half" ? 8 : 12;
      for (let j = 0; j <= (cut === "full" ? count - 1 : count); j++) {
        const a = cut === "full" ? Math.PI * j / count : range[0] + (range[1] - range[0]) * j / count;
        const boundary = cut !== "full" && (j === 0 || j === count);
        path(hs.map(h => toGlobal(frame, [h * Math.cos(a), h * Math.sin(a), localSag(s, h)])),
          boundary ? cutEdge : wire, boundary ? 2.8 : 1);
      }
      const edgeZ = localSag(s, s.clear);
      path(Array.from({length: 97}, (_, k) => edgePoint(s.clear, range[0] + (range[1] - range[0]) * k / 96, edgeZ)), rim, rimWidth);
      if (hasBevel) {
        path(Array.from({length: 97}, (_, k) => edgePoint(mechR, range[0] + (range[1] - range[0]) * k / 96, edgeZ)), "#35657d", 1.8);
        const spokeCount = cut === "full" ? 8 : 4;
        for (let j = 0; j <= (cut === "full" ? spokeCount - 1 : spokeCount); j++) {
          const a = cut === "full" ? 2 * Math.PI * j / spokeCount : range[0] + (range[1] - range[0]) * j / spokeCount;
          path([edgePoint(s.clear, a, edgeZ), edgePoint(mechR, a, edgeZ)], "#35657d8c", 1.2);
        }
      }
      return;
    }
    const edgeZ = profile.at(-1)[0];
    if(cut==="full"){
      for (let j = 0; j < 8; j++) {
        const a = Math.PI * j / 8;
        path(profile.map(([z, h]) => [h * Math.cos(a), h * Math.sin(a), z]), wire, 1);
      }
    }else{
      const half=profile.filter(([,h])=>h>=0), count=cut==="half"?8:12;
      for(let j=0;j<=count;j++){
        const a=range[0]+(range[1]-range[0])*j/count;
        const boundary=j===0||j===count;
        path(half.map(([z,h])=>[h*Math.cos(a),h*Math.sin(a),z]), boundary ? cutEdge : wire, boundary ? 2.8 : 1);
      }
    }
    path(ring(edgeZ, profile.at(-1)[1]), rim, rimWidth);
    if (hasBevel) {
      path(ring(edgeZ, mechR), "#35657d", 1.8);
      const spokeCount = cut === "full" ? 8 : 4;
      for (let j = 0; j <= (cut === "full" ? spokeCount - 1 : spokeCount); j++) {
        const a = cut === "full" ? 2 * Math.PI * j / spokeCount : range[0] + (range[1] - range[0]) * j / spokeCount;
        path([edgePoint(s.clear, a, edgeZ), edgePoint(mechR, a, edgeZ)], "#35657d8c", 1.2);
      }
    }
  });
  // 绘制镜片与胶合组的外机械柱面线框
  for (const el of elems) {
    const firstIdx = el.surfaces[0] - 1, lastIdx = el.surfaces.at(-1) - 1;
    const mechR = el.mech_mm;
    const pFirst = line.profiles_mm[firstIdx], pLast = line.profiles_mm[lastIdx];
    if (!pFirst?.length || !pLast?.length) continue;
    const sFirst = lens.surfaces[firstIdx], sLast = lens.surfaces[lastIdx];
    const fFirst = line.frames?.[firstIdx], fLast = line.frames?.[lastIdx];
    const barrelAngles = cut === "full"
      ? Array.from({length: 8}, (_, k) => 2 * Math.PI * k / 8)
      : [range[0], (range[0] + range[1]) / 2, range[1]];
    for (const a of barrelAngles) {
      const edge=(i)=>meshPoint(i,Math.round(a*(line.toroidal_sag_mm[i+1].length-1)/(2*Math.PI)),-1,mechR);
      const p0 = line.toroidal_sag_mm?.[firstIdx+1] ? edge(firstIdx) : fFirst && line.coaxial === false
        ? toGlobal(fFirst, [Math.cos(a) * mechR, Math.sin(a) * mechR, localSag(sFirst, sFirst.clear)])
        : [Math.cos(a) * mechR, Math.sin(a) * mechR, pFirst.at(-1)[0]];
      const p1 = line.toroidal_sag_mm?.[lastIdx+1] ? edge(lastIdx) : fLast && line.coaxial === false
        ? toGlobal(fLast, [Math.cos(a) * mechR, Math.sin(a) * mechR, localSag(sLast, sLast.clear)])
        : [Math.cos(a) * mechR, Math.sin(a) * mechR, pLast.at(-1)[0]];
      path([p0, p1], "#35657d90", 1.4);
    }
  }
  for (const [i, field] of line.fields.entries()) {
    if (hiddenFields.has(i)) continue;
    for (const [rayIndex,ray] of field.rays_xyz_mm.entries()){
      path(ray,palette(i)+"85",1.7);
      spaceInspection.displayed.push({fieldIndex:i,field,rayIndex,points:ray,projected:ray.map(project)});
    }
  }
  const ray=spaceInspection.selected;
  if(ray){
    path(ray.points,"#b8580a",4);
    for(const p of ray.points){
      const [x,y]=project(p);
      ctx.beginPath();ctx.arc(x,y,4,0,2*Math.PI);
      ctx.fillStyle="#fff";ctx.fill();ctx.strokeStyle="#b8580a";ctx.lineWidth=2;ctx.stroke();
    }
  }
  ctx.font = "22px Segoe UI, sans-serif";
  ctx.fillStyle = "#597389";
  ctx.fillText(line.wavelength_nm+" nm · "+$("spaceView").selectedOptions[0].text+
    " · "+$("spaceCut").selectedOptions[0].text+" · 仅线框显示",24,32);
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
    for(const child of el.querySelectorAll("path,polyline")){
      child.setAttribute("stroke",style.stroke);
      child.setAttribute("stroke-width",style.strokeWidth.replace(/px$/,""));
    }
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
    $("pickSpaceRay").hidden=!spatial;
    $("spaceRayPrompt").hidden=!spatial;
    $("spaceRayDetails").hidden=!spatial;
    $("spaceViewLabel").hidden=!spatial;
    $("spaceCutLabel").hidden=!spatial;
    if (spatial) drawSpace();
  };
  $("spaceView").onchange=()=>{
    const preset=spaceViews[$("spaceView").value];
    if(!preset)return;
    Object.assign(camera,preset);drawSpace();
  };
  $("spaceCut").onchange=drawSpace;
  $("pickSpaceRay").onclick=()=>{
    if(!lines[Number($("line").value)]){status("请先执行追迹。",true);return;}
    spaceInspection.active=!spaceInspection.active;
    if(!spaceInspection.active)resetSpaceRayInspection(spaceInspection.line);
    showSpaceRay();drawSpace();
  };
  $("spaceRayCandidates").onchange=()=>{
    const selected=spaceInspection.candidates[+$("spaceRayCandidates").value];
    if(selected){spaceInspection.selected=selected;showSpaceRay();drawSpace();}
  };
  let pointerStart=null,dragged=false;
  canvas.onpointerdown = e => {
    if(e.button!==0)return;
    pointerStart=[e.clientX,e.clientY];dragged=false;
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = e => {
    if (!canvas.hasPointerCapture(e.pointerId)||!pointerStart) return;
    if(!dragged&&spaceInspection.active&&Math.hypot(e.clientX-pointerStart[0],e.clientY-pointerStart[1])<5)return;
    dragged=true;
    camera.yaw += e.movementX * 0.009;
    camera.pitch += e.movementY * 0.009;
    $("spaceView").value="free";
    drawSpace();
  };
  canvas.onpointerup=e=>{
    if(pointerStart&&!dragged&&spaceInspection.active)pickSpaceRay(e);
    pointerStart=null;
  };
  canvas.onpointercancel=()=>{pointerStart=null;};
  canvas.onwheel = e => {
    e.preventDefault();
    camera.scale = Math.max(0.15, Math.min(12, camera.scale * Math.exp(-e.deltaY * 0.001)));
    drawSpace();
  };
  canvas.ondblclick = () => {
    Object.assign(camera, {...spaceViews.default,scale:1});
    $("spaceView").value="default";
    drawSpace();
  };
}
