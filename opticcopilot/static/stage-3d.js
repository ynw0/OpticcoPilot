"use strict";

// Offline 3D Whitebox Director Stage (3D 白模导演台与预演) for OpticcoPilot image_simulation.
// Pure Canvas2D Z-sorted 3D shaded clay renderer — zero external dependencies, 100% offline.

const STAGE3D_CATALOG=[
  {type:"person",name:"行人",defaultZ:18,defaultY:0,color:"#e2e8f0",accent:"#94a3b8"},
  {type:"camo_person",name:"迷彩人",defaultZ:24,defaultY:0,color:"#56664a",accent:"#3e4a35"},
  {type:"car",name:"轿车",defaultZ:28,defaultY:0,color:"#d8e2ec",accent:"#64748b"},
  {type:"armored",name:"装甲车",defaultZ:42,defaultY:0,color:"#6f7864",accent:"#4b5343"},
  {type:"ship",name:"船只",defaultZ:120,defaultY:0,color:"#cbd5e1",accent:"#3b5575"},
  {type:"drone",name:"无人机",defaultZ:22,defaultY:6.5,color:"#e2e8f0",accent:"#334155"},
  {type:"tree",name:"树木",defaultZ:22,defaultY:0,color:"#4e6e48",accent:"#6b4f3a"},
  {type:"building",name:"建筑",defaultZ:48,defaultY:0,color:"#d5dde5",accent:"#94a3b8"},
  {type:"chart",name:"光学靶板",defaultZ:10,defaultY:0,color:"#f8fafc",accent:"#1e293b"},
];

const STAGE3D_PRESETS=[
  {
    id:"forest_camo",name:"林间迷彩与行人",
    camHeight:1.7,camPitch:-2,camYaw:0,ground:"forest",
    items:[
      {type:"tree",x:-3.8,y:0,z:14,yaw:10,scale:1.0},
      {type:"tree",x:3.4,y:0,z:16,yaw:45,scale:1.15},
      {type:"tree",x:-1.8,y:0,z:27,yaw:20,scale:1.2},
      {type:"tree",x:4.6,y:0,z:30,yaw:60,scale:1.05},
      {type:"tree",x:0.5,y:0,z:38,yaw:30,scale:1.3},
      {type:"person",x:-1.1,y:0,z:15,yaw:15,scale:1.0},
      {type:"camo_person",x:1.4,y:0,z:23,yaw:-20,scale:1.0},
      {type:"person",x:0.2,y:0,z:33,yaw:5,scale:1.0},
    ]
  },
  {
    id:"road_mix",name:"道路车与人",
    camHeight:1.8,camPitch:-2,camYaw:0,ground:"road",
    items:[
      {type:"car",x:-2.2,y:0,z:18,yaw:6,scale:1.0},
      {type:"person",x:2.6,y:0,z:16,yaw:-30,scale:1.0},
      {type:"car",x:1.2,y:0,z:38,yaw:178,scale:1.0},
      {type:"tree",x:-7.2,y:0,z:24,yaw:0,scale:1.1},
      {type:"tree",x:7.5,y:0,z:32,yaw:35,scale:1.2},
      {type:"building",x:-10,y:0,z:55,yaw:0,scale:1.0},
    ]
  },
  {
    id:"sea_harbor",name:"海面船只与码头",
    camHeight:4.5,camPitch:-4,camYaw:0,ground:"sea",
    items:[
      {type:"ship",x:-6,y:0,z:65,yaw:28,scale:1.0},
      {type:"ship",x:14,y:0,z:135,yaw:-20,scale:1.25},
      {type:"building",x:-14,y:0,z:32,yaw:10,scale:0.9},
      {type:"person",x:-5.5,y:0,z:24,yaw:25,scale:1.0},
      {type:"car",x:-9.5,y:0,z:28,yaw:80,scale:1.0},
    ]
  },
  {
    id:"drone_air",name:"低空无人机与地面",
    camHeight:1.6,camPitch:6,camYaw:0,ground:"field",
    items:[
      {type:"drone",x:0.4,y:6.5,z:18,yaw:20,scale:1.0},
      {type:"drone",x:-3.5,y:10.5,z:36,yaw:-30,scale:1.0},
      {type:"person",x:-1.8,y:0,z:20,yaw:15,scale:1.0},
      {type:"armored",x:4.2,y:0,z:32,yaw:-25,scale:1.0},
      {type:"tree",x:8.5,y:0,z:28,yaw:10,scale:1.1},
    ]
  }
];

function _vSub(a,b){return [a[0]-b[0],a[1]-b[1],a[2]-b[2]];}
function _vCross(a,b){return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];}
function _vDot(a,b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
function _vNorm(a){const l=Math.hypot(a[0],a[1],a[2])||1;return [a[0]/l,a[1]/l,a[2]/l];}

function _hexToRgb(hex){
  const h=String(hex||"#d8e2ec").replace("#","");
  const n=parseInt(h.length===3?h.split("").map(c=>c+c).join(""):h,16);
  return [(n>>16)&255,(n>>8)&255,n&255];
}
function _shadeHex(hex,factor,fogMix,fogRgb){
  const [r,g,b]=_hexToRgb(hex);
  const f=Math.max(0.18,Math.min(1.25,factor));
  const m=Math.max(0,Math.min(0.85,fogMix));
  const rr=Math.round((r*f)*(1-m)+fogRgb[0]*m);
  const gg=Math.round((g*f)*(1-m)+fogRgb[1]*m);
  const bb=Math.round((b*f)*(1-m)+fogRgb[2]*m);
  return `rgb(${Math.min(255,rr)},${Math.min(255,gg)},${Math.min(255,bb)})`;
}

// Build a 3D box as 6 quads in local coordinates centered on (cx, cy, cz) with size (sx, sy, sz).
function _boxFaces(cx,cy,cz,sx,sy,sz,color){
  const hx=sx/2,hy=sy/2,hz=sz/2;
  const v=[
    [cx-hx,cy-hy,cz-hz],[cx+hx,cy-hy,cz-hz],[cx+hx,cy+hy,cz-hz],[cx-hx,cy+hy,cz-hz],
    [cx-hx,cy-hy,cz+hz],[cx+hx,cy-hy,cz+hz],[cx+hx,cy+hy,cz+hz],[cx-hx,cy+hy,cz+hz],
  ];
  return [
    {pts:[v[0],v[1],v[2],v[3]],color}, // front (-z)
    {pts:[v[5],v[4],v[7],v[6]],color}, // back (+z)
    {pts:[v[4],v[0],v[3],v[7]],color}, // left (-x)
    {pts:[v[1],v[5],v[6],v[2]],color}, // right (+x)
    {pts:[v[3],v[2],v[6],v[7]],color}, // top (+y)
    {pts:[v[4],v[5],v[1],v[0]],color}, // bottom (-y)
  ];
}

// Build a 4-sided pyramid (for tree foliage cones).
function _pyramidFaces(cx,baseY,cz,w,h,color){
  const hw=w/2;
  const b0=[cx-hw,baseY,cz-hw],b1=[cx+hw,baseY,cz-hw],b2=[cx+hw,baseY,cz+hw],b3=[cx-hw,baseY,cz+hw];
  const top=[cx,baseY+h,cz];
  return [
    {pts:[b0,b1,top],color},{pts:[b1,b2,top],color},
    {pts:[b2,b3,top],color},{pts:[b3,b0,top],color},
  ];
}

// Return local-space shaded whitebox mesh faces for each object type (units in meters).
function _buildModelFaces(item,whiteboxMode){
  const cat=STAGE3D_CATALOG.find(c=>c.type===item.type)||STAGE3D_CATALOG[0];
  const c1=whiteboxMode?"#e4eaf1":(item.color||cat.color);
  const c2=whiteboxMode?"#b8c5d4":(item.accent||cat.accent);
  const dark=whiteboxMode?"#7d8ea3":"#334155";
  const faces=[];
  if(item.type==="person"||item.type==="camo_person"){
    const pants=whiteboxMode?"#c7d2df":(item.type==="camo_person"?"#4a5840":"#475569");
    const skin=whiteboxMode?"#e9eef5":"#d6b49c";
    faces.push(
      ..._boxFaces(-0.12,0.42,0,0.16,0.84,0.18,pants),
      ..._boxFaces(0.12,0.42,0,0.16,0.84,0.18,pants),
      ..._boxFaces(0,1.14,0,0.42,0.62,0.24,c1),
      ..._boxFaces(-0.30,1.10,0,0.13,0.54,0.15,c2),
      ..._boxFaces(0.30,1.10,0,0.13,0.54,0.15,c2),
      ..._boxFaces(0,1.60,0,0.22,0.25,0.22,skin),
    );
  }else if(item.type==="car"){
    faces.push(
      ..._boxFaces(0,0.55,0,1.8,0.66,4.5,c1),
      ..._boxFaces(0,1.12,-0.15,1.52,0.52,2.2,c2),
      ..._boxFaces(-0.88,0.32,1.35,0.24,0.64,0.64,dark),
      ..._boxFaces(0.88,0.32,1.35,0.24,0.64,0.64,dark),
      ..._boxFaces(-0.88,0.32,-1.35,0.24,0.64,0.64,dark),
      ..._boxFaces(0.88,0.32,-1.35,0.24,0.64,0.64,dark),
    );
  }else if(item.type==="armored"){
    faces.push(
      ..._boxFaces(0,0.88,0,2.6,1.15,6.5,c1),
      ..._boxFaces(0,1.76,0.3,1.65,0.65,2.2,c2),
      ..._boxFaces(0,1.82,-1.8,0.22,0.22,2.5,dark),
      ..._boxFaces(-1.28,0.45,1.9,0.36,0.9,0.9,dark),
      ..._boxFaces(1.28,0.45,1.9,0.36,0.9,0.9,dark),
      ..._boxFaces(-1.28,0.45,0,0.36,0.9,0.9,dark),
      ..._boxFaces(1.28,0.45,0,0.36,0.9,0.9,dark),
      ..._boxFaces(-1.28,0.45,-1.9,0.36,0.9,0.9,dark),
      ..._boxFaces(1.28,0.45,-1.9,0.36,0.9,0.9,dark),
    );
  }else if(item.type==="ship"){
    faces.push(
      ..._boxFaces(0,1.1,0,4.5,2.2,18.0,c2),
      ..._boxFaces(0,3.1,-1.5,3.4,2.0,6.5,c1),
      ..._boxFaces(0,4.9,-2.2,0.4,1.8,0.4,dark),
    );
  }else if(item.type==="drone"){
    faces.push(
      ..._boxFaces(0,0,0,0.32,0.14,0.38,c1),
      ..._boxFaces(0,0.03,0,0.92,0.05,0.08,c2),
      ..._boxFaces(0,0.03,0,0.08,0.05,0.92,c2),
      ..._boxFaces(-0.44,0.08,0,0.28,0.03,0.28,dark),
      ..._boxFaces(0.44,0.08,0,0.28,0.03,0.28,dark),
      ..._boxFaces(0,0.08,-0.44,0.28,0.03,0.28,dark),
      ..._boxFaces(0,0.08,0.44,0.28,0.03,0.28,dark),
    );
  }else if(item.type==="tree"){
    faces.push(
      ..._boxFaces(0,1.2,0,0.48,2.4,0.48,c2),
      ..._pyramidFaces(0,2.0,0,3.4,2.4,c1),
      ..._pyramidFaces(0,3.4,0,2.6,2.1,c1),
      ..._pyramidFaces(0,4.6,0,1.7,1.8,c1),
    );
  }else if(item.type==="building"){
    faces.push(
      ..._boxFaces(0,2.5,0,8.0,5.0,6.0,c1),
      ..._boxFaces(0,5.15,0,8.2,0.3,6.2,c2),
    );
  }else if(item.type==="chart"){
    faces.push(
      ..._boxFaces(0,0.45,0.06,0.1,0.9,0.1,dark),
      ..._boxFaces(0,1.15,0,1.0,1.0,0.06,c1),
      ..._boxFaces(-0.26,1.15,-0.04,0.14,0.72,0.02,dark),
      ..._boxFaces(0.0,1.15,-0.04,0.14,0.72,0.02,dark),
      ..._boxFaces(0.26,1.15,-0.04,0.14,0.72,0.02,dark),
    );
  }
  return faces;
}

function _transformPoint(pt,item){
  const s=item.scale||1;
  const rad=(item.yaw||0)*Math.PI/180;
  const c=Math.cos(rad),sn=Math.sin(rad);
  const lx=pt[0]*s,ly=pt[1]*s,lz=pt[2]*s;
  return [
    item.x + lx*c + lz*sn,
    item.y + ly,
    item.z - lx*sn + lz*c,
  ];
}

function _envTheme(illum,ground){
  const night=["urban_night","full_moon","quarter_moon","starlight","overcast_starlight"].includes(illum);
  const twilight=illum==="twilight";
  const overcast=illum==="overcast";
  let skyTop="#5d94cc",skyBot="#cfe2f3",gnd="#7e8f75",fog=[198,217,236],lightDir=_vNorm([-0.45,0.82,-0.35]);
  if(overcast){skyTop="#9aa8b5";skyBot="#d3dbe2";gnd="#768074";fog=[205,212,218];}
  else if(twilight){skyTop="#1f2c4d";skyBot="#9a6e5b";gnd="#46423d";fog=[112,92,90];lightDir=_vNorm([-0.7,0.35,-0.5]);}
  else if(night){skyTop="#09101f";skyBot="#182438";gnd="#171f28";fog=[20,30,45];lightDir=_vNorm([0.3,0.7,-0.6]);}
  if(ground==="sea")gnd=night?"#0f2035":twilight?"#293c54":"#386a94";
  else if(ground==="road")gnd=night?"#1a1e24":twilight?"#3e3d3c":"#6d7478";
  else if(ground==="forest")gnd=night?"#131d16":twilight?"#2f392c":"#556b4d";
  return {night,twilight,skyTop,skyBot,gnd,fog,lightDir};
}

function createStage3DState(init={}){
  const preset=STAGE3D_PRESETS[0];
  let nextId=1;
  return {
    open:Boolean(init.open),
    mode:"director", // "director" | "camera"
    whitebox:false,
    illumination:init.illumination||"daylight",
    fovDeg:init.fovDeg||28,
    camHeight:preset.camHeight,
    camPitch:preset.camPitch,
    camYaw:preset.camYaw,
    ground:preset.ground,
    orbitYaw:-0.52,
    orbitPitch:0.36,
    orbitDist:36,
    orbitTarget:[0,1.2,20],
    selectedId:null,
    nextId:preset.items.length+1,
    items:preset.items.map(it=>({id:nextId++,...it})),
  };
}

function renderStage3DFrame(ctx,w,h,state,options={}){
  const isCamera=options.forceCamera||state.mode==="camera";
  const clean=Boolean(options.clean);
  const theme=_envTheme(state.illumination,state.ground);

  // Build camera basis (right, up, forward) & focal length
  let camPos,fwd,fovHalfRad;
  if(isCamera){
    camPos=[0,state.camHeight,0];
    const yaw=state.camYaw*Math.PI/180;
    const pitch=state.camPitch*Math.PI/180;
    fwd=_vNorm([Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),Math.cos(yaw)*Math.cos(pitch)]);
    fovHalfRad=Math.max(4,Math.min(70,state.fovDeg||14))*Math.PI/180;
  }else{
    const tgt=state.orbitTarget;
    const cp=Math.cos(state.orbitPitch),sp=Math.sin(state.orbitPitch);
    camPos=[
      tgt[0]+Math.sin(state.orbitYaw)*cp*state.orbitDist,
      Math.max(0.6,tgt[1]+sp*state.orbitDist),
      tgt[2]-Math.cos(state.orbitYaw)*cp*state.orbitDist,
    ];
    fwd=_vNorm(_vSub(tgt,camPos));
    fovHalfRad=26*Math.PI/180;
  }
  const worldUp=[0,1,0];
  let right=_vCross(worldUp,fwd);
  if(Math.hypot(right[0],right[1],right[2])<1e-4)right=[1,0,0];
  else right=_vNorm(right);
  const up=_vCross(fwd,right);
  const focal=(h/2)/Math.tan(fovHalfRad);

  function project(pt){
    const rel=_vSub(pt,camPos);
    const cz=_vDot(rel,fwd);
    if(cz<=0.25)return null;
    const cx=_vDot(rel,right);
    const cy=_vDot(rel,up);
    return {x:w/2+(cx/cz)*focal,y:h/2-(cy/cz)*focal,z:cz};
  }

  // Horizon Y
  const horY=Math.max(-h,Math.min(h*2,h/2+(fwd[1]/Math.max(0.05,Math.hypot(fwd[0],fwd[2])))*focal));
  const skyGrad=ctx.createLinearGradient(0,0,0,Math.max(20,horY));
  skyGrad.addColorStop(0,theme.skyTop);
  skyGrad.addColorStop(1,theme.skyBot);
  ctx.fillStyle=skyGrad;
  ctx.fillRect(0,0,w,h);

  // Stars for night presets
  if(theme.night){
    ctx.fillStyle="rgba(224,242,254,0.8)";
    for(let i=0;i<36;i++){
      const sx=((i*97+19)%100)/100*w;
      const sy=((i*53+11)%100)/100*Math.max(10,Math.min(h,horY-8));
      ctx.fillRect(sx,sy,1.4,1.4);
    }
  }

  // Ground plane fill
  if(horY<h){
    const gGrad=ctx.createLinearGradient(0,Math.max(0,horY),0,h);
    gGrad.addColorStop(0,`rgb(${theme.fog[0]},${theme.fog[1]},${theme.fog[2]})`);
    gGrad.addColorStop(0.18,theme.gnd);
    gGrad.addColorStop(1,theme.gnd);
    ctx.fillStyle=gGrad;
    ctx.fillRect(0,Math.max(0,horY),w,h-Math.max(0,horY));
  }

  // Subtle road strip if road preset
  if(state.ground==="road"){
    const roadPts=[[-4.2,0.01,1],[4.2,0.01,1],[4.2,0.01,140],[-4.2,0.01,140]].map(project);
    if(roadPts.every(Boolean)){
      ctx.fillStyle=theme.night?"#222831":"#475569";
      ctx.beginPath();
      ctx.moveTo(roadPts[0].x,roadPts[0].y);
      for(let i=1;i<4;i++)ctx.lineTo(roadPts[i].x,roadPts[i].y);
      ctx.closePath();ctx.fill();
    }
  }

  // Meter grid & optical camera frustum (director mode only, hidden in clean capture)
  if(!clean&&!isCamera){
    ctx.lineWidth=1;
    ctx.strokeStyle=theme.night?"rgba(148,163,184,0.18)":"rgba(30,58,95,0.16)";
    for(let x=-40;x<=40;x+=5){
      const a=project([x,0,0]),b=project([x,0,120]);
      if(a&&b){ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();}
    }
    for(let z=0;z<=120;z+=5){
      const a=project([-40,0,z]),b=project([40,0,z]);
      if(a&&b){ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();}
    }

    // Draw optical camera box + blue FOV frustum pyramid
    const oPos=[0,state.camHeight,0];
    const yaw=state.camYaw*Math.PI/180,pitch=state.camPitch*Math.PI/180;
    const oFwd=_vNorm([Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),Math.cos(yaw)*Math.cos(pitch)]);
    const oRight=_vNorm(_vCross([0,1,0],oFwd));
    const oUp=_vCross(oFwd,oRight);
    const fDist=32;
    const halfSpan=fDist*Math.tan(Math.max(4,Math.min(70,state.fovDeg||14))*Math.PI/180);
    const corners=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([sx,sy])=>[
      oPos[0]+oFwd[0]*fDist+oRight[0]*sx*halfSpan+oUp[0]*sy*halfSpan,
      oPos[1]+oFwd[1]*fDist+oRight[1]*sx*halfSpan+oUp[1]*sy*halfSpan,
      oPos[2]+oFwd[2]*fDist+oRight[2]*sx*halfSpan+oUp[2]*sy*halfSpan,
    ]);
    const pOrigin=project(oPos);
    const pCorners=corners.map(project);
    if(pOrigin&&pCorners.every(Boolean)){
      ctx.strokeStyle="#2563eb";ctx.lineWidth=1.5;
      for(const pc of pCorners){
        ctx.beginPath();ctx.moveTo(pOrigin.x,pOrigin.y);ctx.lineTo(pc.x,pc.y);ctx.stroke();
      }
      ctx.beginPath();
      ctx.moveTo(pCorners[0].x,pCorners[0].y);
      for(let i=1;i<4;i++)ctx.lineTo(pCorners[i].x,pCorners[i].y);
      ctx.closePath();
      ctx.fillStyle="rgba(37,99,235,0.08)";ctx.fill();ctx.stroke();
      ctx.fillStyle="#1d4ed8";
      ctx.beginPath();ctx.arc(pOrigin.x,pOrigin.y,5,0,Math.PI*2);ctx.fill();
    }
  }

  // Gather all 3D faces across all scene objects + compute screen hit boxes
  const drawList=[];
  const hitBoxes=[];
  for(const item of state.items){
    const localFaces=_buildModelFaces(item,state.whitebox);
    let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity,sumZ=0,cntZ=0;
    for(const f of localFaces){
      const wPts=f.pts.map(pt=>_transformPoint(pt,item));
      const pPts=wPts.map(project);
      if(pPts.some(p=>!p))continue;
      const n=_vNorm(_vCross(_vSub(wPts[1],wPts[0]),_vSub(wPts[2],wPts[0])));
      const center=[
        wPts.reduce((s,p)=>s+p[0],0)/wPts.length,
        wPts.reduce((s,p)=>s+p[1],0)/wPts.length,
        wPts.reduce((s,p)=>s+p[2],0)/wPts.length,
      ];
      const depth=pPts.reduce((s,p)=>s+p.z,0)/pPts.length;
      const ndl=Math.abs(_vDot(n,theme.lightDir));
      const light=(theme.night?0.32:0.46)+ndl*(theme.night?0.45:0.62);
      const fogMix=1-Math.exp(-depth/260);
      drawList.push({
        itemId:item.id,
        pPts,
        depth,
        fill:_shadeHex(f.color,light,fogMix,theme.fog),
        selected:!clean&&item.id===state.selectedId,
      });
      for(const pp of pPts){
        if(pp.x<minX)minX=pp.x;if(pp.x>maxX)maxX=pp.x;
        if(pp.y<minY)minY=pp.y;if(pp.y>maxY)maxY=pp.y;
        sumZ+=pp.z;cntZ++;
      }
    }
    if(cntZ>0){
      hitBoxes.push({id:item.id,minX,minY,maxX,maxY,z:sumZ/cntZ});
    }
  }

  // Painter's algorithm (back to front)
  drawList.sort((a,b)=>b.depth-a.depth);
  for(const poly of drawList){
    ctx.beginPath();
    ctx.moveTo(poly.pPts[0].x,poly.pPts[0].y);
    for(let i=1;i<poly.pPts.length;i++)ctx.lineTo(poly.pPts[i].x,poly.pPts[i].y);
    ctx.closePath();
    ctx.fillStyle=poly.fill;
    ctx.fill();
    ctx.strokeStyle=poly.selected?"#f59e0b":(theme.night?"rgba(15,23,42,0.55)":"rgba(30,41,59,0.28)");
    ctx.lineWidth=poly.selected?1.4:0.7;
    ctx.stroke();
  }

  // HUD label in non-clean preview
  if(!clean){
    ctx.fillStyle="rgba(15,23,42,0.62)";
    ctx.fillRect(8,8,215,22);
    ctx.fillStyle="#f8fafc";
    ctx.font="12px system-ui,sans-serif";
    ctx.fillText(isCamera?`镜头机位视角 · 半视场 ${state.fovDeg.toFixed(1)}°`:"3D 导演视角（拖空白旋转 / 拖物体移动）",14,23);
  }

  return {hitBoxes,camPos,fwd,right,up,focal};
}

function mountDirectorStage3D(container,state,options={}){
  const wrap=document.createElement("div");
  wrap.className="stage3dWrap";

  // Top bar: presets + add whitebox + view toggle + render to optics
  const bar=document.createElement("div");
  bar.className="stage3dBar";

  const presetSel=document.createElement("select");
  presetSel.title="一键切换 3D 白模场景预设";
  presetSel.add(new Option("场景预设…",""));
  for(const pr of STAGE3D_PRESETS)presetSel.add(new Option(pr.name,pr.id));
  presetSel.onchange=()=>{
    const pr=STAGE3D_PRESETS.find(x=>x.id===presetSel.value);
    if(!pr)return;
    let nid=1;
    state.camHeight=pr.camHeight;state.camPitch=pr.camPitch;state.camYaw=pr.camYaw;state.ground=pr.ground;
    state.items=pr.items.map(it=>({id:nid++,...it}));
    state.nextId=nid;state.selectedId=state.items[0]?.id??null;
    presetSel.value="";
    redraw();syncInspector();
  };

  const addSel=document.createElement("select");
  addSel.title="向 3D 空间添加白模物体";
  addSel.add(new Option("＋ 添加白模…",""));
  for(const c of STAGE3D_CATALOG)addSel.add(new Option(`＋ ${c.name}`,c.type));
  addSel.onchange=()=>{
    const c=STAGE3D_CATALOG.find(x=>x.type===addSel.value);
    if(!c)return;
    const item={id:state.nextId++,type:c.type,x:Number(((Math.random()-0.5)*4).toFixed(1)),y:c.defaultY,z:c.defaultZ,yaw:0,scale:1.0};
    state.items.push(item);
    state.selectedId=item.id;
    addSel.value="";
    redraw();syncInspector();
  };

  const modeBtn=document.createElement("button");
  modeBtn.type="button";
  const updateModeBtn=()=>{modeBtn.textContent=state.mode==="director"?"切到镜头机位":"切回 3D 导演视角";};
  modeBtn.onclick=()=>{state.mode=state.mode==="director"?"camera":"director";updateModeBtn();redraw();};
  updateModeBtn();

  const clayBtn=document.createElement("button");
  clayBtn.type="button";
  const updateClayBtn=()=>{clayBtn.textContent=state.whitebox?"材质：纯白模":"材质：带色白模";};
  clayBtn.onclick=()=>{state.whitebox=!state.whitebox;updateClayBtn();redraw();};
  updateClayBtn();

  const illumSel=document.createElement("select");
  for(const [k,v] of [["daylight","日光"],["overcast","阴天"],["twilight","黄昏"],["urban_night","城市夜景"],["full_moon","满月夜"],["starlight","星光夜"]]){
    illumSel.add(new Option("照明："+v,k));
  }
  illumSel.value=state.illumination;
  illumSel.onchange=()=>{state.illumination=illumSel.value;redraw();};

  const renderBtn=document.createElement("button");
  renderBtn.type="button";
  renderBtn.className="primary";
  renderBtn.textContent="渲染到光学像面";
  renderBtn.title="从当前镜头机位抓取 3D 白模画面并送入 Optiland 真实光学追迹";
  renderBtn.onclick=()=>{
    const off=document.createElement("canvas");
    off.width=512;off.height=512;
    const octx=off.getContext("2d");
    renderStage3DFrame(octx,512,512,state,{forceCamera:true,clean:true});
    const pngB64=off.toDataURL("image/png");
    const sel=state.items.find(it=>it.id===state.selectedId);
    const focusZ=sel?Math.max(0.5,sel.z):(state.items.length?Math.max(0.5,Math.min(...state.items.map(i=>Math.max(0.5,i.z)))):20);
    if(typeof options.onRenderToOptics==="function"){
      options.onRenderToOptics({pngB64,objectDistanceM:Number(focusZ.toFixed(2)),illumination:state.illumination});
    }
  };

  bar.append(presetSel,addSel,modeBtn,clayBtn,illumSel,renderBtn);

  // Main canvas
  const canvas=document.createElement("canvas");
  canvas.className="stage3dCanvas";
  canvas.width=680;canvas.height=340;
  const ctx=canvas.getContext("2d");

  // Inspector bar for selected object & camera height/pitch
  const props=document.createElement("div");
  props.className="stage3dProps";

  let lastFrame=null;
  function redraw(){
    lastFrame=renderStage3DFrame(ctx,canvas.width,canvas.height,state);
  }

  function screenToGround(sx,sy){
    if(!lastFrame)return null;
    const {camPos,fwd,right,up,focal}=lastFrame;
    const dx=(sx-canvas.width/2)/focal;
    const dy=-(sy-canvas.height/2)/focal;
    const dir=_vNorm([
      fwd[0]+right[0]*dx+up[0]*dy,
      fwd[1]+right[1]*dx+up[1]*dy,
      fwd[2]+right[2]*dx+up[2]*dy,
    ]);
    if(Math.abs(dir[1])<1e-4)return null;
    const t=-camPos[1]/dir[1];
    if(t<=0||t>500)return null;
    return [camPos[0]+dir[0]*t,camPos[2]+dir[2]*t];
  }

  let drag=null;
  canvas.addEventListener("pointerdown",ev=>{
    const rect=canvas.getBoundingClientRect();
    const sx=(ev.clientX-rect.left)*(canvas.width/rect.width);
    const sy=(ev.clientY-rect.top)*(canvas.height/rect.height);
    canvas.setPointerCapture(ev.pointerId);

    // Hit test front-to-back
    let hit=null;
    if(lastFrame){
      const sorted=[...lastFrame.hitBoxes].sort((a,b)=>a.z-b.z);
      for(const b of sorted){
        if(sx>=b.minX-6&&sx<=b.maxX+6&&sy>=b.minY-6&&sy<=b.maxY+6){hit=b;break;}
      }
    }
    if(hit&&state.mode==="director"&&!ev.shiftKey&&ev.button===0){
      state.selectedId=hit.id;
      const item=state.items.find(it=>it.id===hit.id);
      const gPt=screenToGround(sx,sy);
      drag={kind:"move",item,offsetX:gPt?item.x-gPt[0]:0,offsetZ:gPt?item.z-gPt[1]:0};
      redraw();syncInspector();
      return;
    }
    drag={
      kind:(ev.shiftKey||ev.button===2)?"pan":"orbit",
      sx:ev.clientX,sy:ev.clientY,
      yaw:state.mode==="director"?state.orbitYaw:state.camYaw,
      pitch:state.mode==="director"?state.orbitPitch:state.camPitch,
      tgt:[...state.orbitTarget],
    };
  });

  canvas.addEventListener("pointermove",ev=>{
    if(!drag)return;
    const rect=canvas.getBoundingClientRect();
    if(drag.kind==="move"&&drag.item){
      const sx=(ev.clientX-rect.left)*(canvas.width/rect.width);
      const sy=(ev.clientY-rect.top)*(canvas.height/rect.height);
      const gPt=screenToGround(sx,sy);
      if(gPt){
        drag.item.x=Number((gPt[0]+drag.offsetX).toFixed(1));
        drag.item.z=Number(Math.max(1.0,gPt[1]+drag.offsetZ).toFixed(1));
        redraw();syncInspector();
      }
    }else if(drag.kind==="orbit"){
      const dx=ev.clientX-drag.sx,dy=ev.clientY-drag.sy;
      if(state.mode==="director"){
        state.orbitYaw=drag.yaw+dx*0.008;
        state.orbitPitch=Math.max(0.06,Math.min(1.42,drag.pitch+dy*0.008));
      }else{
        state.camYaw=Math.max(-60,Math.min(60,drag.yaw+dx*0.18));
        state.camPitch=Math.max(-35,Math.min(35,drag.pitch-dy*0.18));
      }
      redraw();syncInspector();
    }else if(drag.kind==="pan"&&state.mode==="director"){
      const dx=(ev.clientX-drag.sx)*0.08,dy=(ev.clientY-drag.sy)*0.08;
      state.orbitTarget=[drag.tgt[0]-dx,drag.tgt[1],Math.max(2,drag.tgt[2]+dy)];
      redraw();
    }
  });
  canvas.addEventListener("pointerup",()=>{drag=null;});
  canvas.addEventListener("contextmenu",ev=>ev.preventDefault());
  canvas.addEventListener("wheel",ev=>{
    if(state.mode!=="director")return;
    ev.preventDefault();
    state.orbitDist=Math.max(6,Math.min(160,state.orbitDist*(ev.deltaY>0?1.12:0.89)));
    redraw();
  },{passive:false});

  function mkNum(label,val,step,onChange){
    const l=document.createElement("label");
    l.textContent=label;
    const inp=document.createElement("input");
    inp.type="number";inp.step=String(step);inp.value=String(val);
    inp.oninput=()=>{const v=inp.valueAsNumber;if(Number.isFinite(v)){onChange(v);redraw();}};
    l.append(inp);
    return l;
  }

  function syncInspector(){
    props.replaceChildren();
    const sel=state.items.find(it=>it.id===state.selectedId);
    if(sel){
      const cat=STAGE3D_CATALOG.find(c=>c.type===sel.type);
      const tag=document.createElement("strong");
      tag.textContent=`已选：${cat?.name||sel.type}`;
      props.append(
        tag,
        mkNum("物距 Z(m)",sel.z,0.5,v=>{sel.z=Math.max(0.5,v);}),
        mkNum("横向 X(m)",sel.x,0.5,v=>{sel.x=v;}),
        mkNum("高度 Y(m)",sel.y,0.5,v=>{sel.y=Math.max(0,v);}),
        mkNum("朝向 °",sel.yaw||0,5,v=>{sel.yaw=v;}),
        mkNum("缩放",sel.scale||1,0.1,v=>{sel.scale=Math.max(0.2,v);}),
      );
      const del=document.createElement("button");
      del.type="button";del.textContent="删除";
      del.onclick=()=>{state.items=state.items.filter(x=>x.id!==sel.id);state.selectedId=state.items[0]?.id??null;redraw();syncInspector();};
      props.append(del);
    }else{
      const hint=document.createElement("span");
      hint.textContent="点击 3D 白模选中并拖拽调整位置；";
      props.append(hint);
    }
    props.append(
      mkNum("机位高(m)",state.camHeight,0.2,v=>{state.camHeight=Math.max(0.3,v);}),
      mkNum("俯仰 °",Number(state.camPitch.toFixed(1)),1,v=>{state.camPitch=Math.max(-45,Math.min(45,v));}),
    );
  }

  wrap.append(bar,canvas,props);
  container.append(wrap);
  syncInspector();
  redraw();
  return {redraw};
}

if(typeof module!=="undefined"&&module.exports){
  module.exports={STAGE3D_CATALOG,STAGE3D_PRESETS,createStage3DState};
}
