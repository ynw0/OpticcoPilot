"use strict";

// Offline WebGL (Three.js) 3D Simulation Stage (3D 仿真) with live inline optical sensor simulation.
// Supports 22 bundled .glb models, external .glb/.gltf/.obj import, multi-terrain/platform/UAV-pod modes,
// and physically graded fog (visibility), rain (小/中/大/暴), and snow (小/中/大/暴) particles & extinction.

const STAGE3D_CATALOG=[
  {type:"person",group:"人员目标",name:"常规行人",glb:"/sim_models/person.glb",defaultZ:18,defaultY:0},
  {type:"camo_person",group:"人员目标",name:"林地迷彩人员",glb:"/sim_models/camo_person.glb",defaultZ:24,defaultY:0},
  {type:"patrol_person",group:"人员目标",name:"边防巡逻员",glb:"/sim_models/patrol_person.glb",defaultZ:22,defaultY:0},
  {type:"prone_person",group:"人员目标",name:"卧姿隐蔽人员",glb:"/sim_models/prone_person.glb",defaultZ:20,defaultY:0},
  {type:"car",group:"车辆与舰船",name:"民用轿车",glb:"/sim_models/car.glb",defaultZ:28,defaultY:0},
  {type:"suv_patrol",group:"车辆与舰船",name:"巡逻越野车",glb:"/sim_models/suv_patrol.glb",defaultZ:32,defaultY:0},
  {type:"truck",group:"车辆与舰船",name:"重型运输卡车",glb:"/sim_models/truck.glb",defaultZ:40,defaultY:0},
  {type:"bus",group:"车辆与舰船",name:"城市公交车",glb:"/sim_models/bus.glb",defaultZ:42,defaultY:0},
  {type:"combat_vehicle",group:"车辆与舰船",name:"越野突击车",glb:"/sim_models/combat_vehicle.glb",defaultZ:36,defaultY:0},
  {type:"armored",group:"车辆与舰船",name:"轮式装甲车",glb:"/sim_models/armored.glb",defaultZ:45,defaultY:0},
  {type:"tank",group:"车辆与舰船",name:"履带装甲车",glb:"/sim_models/tank.glb",defaultZ:52,defaultY:0},
  {type:"ship",group:"车辆与舰船",name:"海面大型船只",glb:"/sim_models/ship.glb",defaultZ:110,defaultY:0},
  {type:"speedboat",group:"车辆与舰船",name:"高速快艇",glb:"/sim_models/speedboat.glb",defaultZ:65,defaultY:0},
  {type:"drone",group:"航空与无人机",name:"多旋翼无人机",glb:"/sim_models/drone.glb",defaultZ:22,defaultY:8},
  {type:"fixed_wing_uav",group:"航空与无人机",name:"固定翼无人机",glb:"/sim_models/fixed_wing_uav.glb",defaultZ:75,defaultY:55},
  {type:"helicopter",group:"航空与无人机",name:"低空直升机",glb:"/sim_models/helicopter.glb",defaultZ:90,defaultY:35},
  {type:"tree",group:"环境与设施",name:"针叶松树",glb:"/sim_models/tree.glb",defaultZ:24,defaultY:0},
  {type:"bush",group:"环境与设施",name:"灌木丛",glb:"/sim_models/bush.glb",defaultZ:18,defaultY:0},
  {type:"rock",group:"环境与设施",name:"山地/戈壁岩块",glb:"/sim_models/rock.glb",defaultZ:26,defaultY:0},
  {type:"building",group:"环境与设施",name:"常规建筑",glb:"/sim_models/building.glb",defaultZ:48,defaultY:0},
  {type:"watchtower",group:"环境与设施",name:"边防瞭望塔",glb:"/sim_models/watchtower.glb",defaultZ:55,defaultY:0},
  {type:"fence",group:"环境与设施",name:"边境铁丝网",glb:"/sim_models/fence.glb",defaultZ:26,defaultY:0},
  {type:"radar_station",group:"环境与设施",name:"雷达/光电台站",glb:"/sim_models/radar_station.glb",defaultZ:60,defaultY:0},
  {type:"chart",group:"环境与设施",name:"光学靶板",glb:"/sim_models/chart.glb",defaultZ:10,defaultY:0},
];

// 雾等级（国标 GB/T 27964 / WMO 能见度标准）
const STAGE3D_FOG_LEVELS=[
  {id:"clear",name:"无雾 (20 km)",visM:20000,tint:null},
  {id:"mist",name:"轻雾/霭 (2 km)",visM:2000,tint:0xcfd9e2},
  {id:"fog_moderate",name:"大雾 (500 m)",visM:500,tint:0xd2dbe2},
  {id:"fog_dense",name:"浓雾 (150 m)",visM:150,tint:0xd9e0e6},
  {id:"fog_extreme",name:"强浓雾 (40 m)",visM:40,tint:0xe1e6eb},
  {id:"sandstorm",name:"沙尘暴 (800 m)",visM:800,tint:0xc7ab7e},
];

// 雨等级（小/中/大/暴）
const STAGE3D_RAIN_LEVELS=[
  {id:"none",name:"无雨",visM:Infinity,count:0,len:0,opacity:0},
  {id:"light",name:"小雨",visM:8000,count:450,len:0.55,opacity:0.32},
  {id:"moderate",name:"中雨",visM:4000,count:1200,len:0.85,opacity:0.45},
  {id:"heavy",name:"大雨",visM:1800,count:2600,len:1.25,opacity:0.58},
  {id:"storm",name:"暴雨",visM:700,count:4800,len:1.75,opacity:0.72},
];

// 雪等级（小/中/大/暴）
const STAGE3D_SNOW_LEVELS=[
  {id:"none",name:"无雪",visM:Infinity,count:0,size:0,opacity:0},
  {id:"light",name:"小雪",visM:6000,count:450,size:2.2,opacity:0.55},
  {id:"moderate",name:"中雪",visM:2500,count:1300,size:2.8,opacity:0.70},
  {id:"heavy",name:"大雪",visM:900,count:2800,size:3.6,opacity:0.82},
  {id:"blizzard",name:"暴雪",visM:350,count:5200,size:4.5,opacity:0.92},
];

const STAGE3D_PLATFORMS=[
  {id:"ground",name:"地面机位 (1.7m)",camHeight:1.7,camPitch:-2,camYaw:0},
  {id:"tower",name:"瞭望塔高点 (12m)",camHeight:12.0,camPitch:-11,camYaw:0},
  {id:"uav_a2g",name:"无人机吊舱·空对地 (85m)",camHeight:85.0,camPitch:-34,camYaw:0},
  {id:"uav_a2a",name:"无人机吊舱·空对空 (80m)",camHeight:80.0,camPitch:2,camYaw:0},
];

const STAGE3D_PRESETS=[
  {
    id:"border_patrol",name:"边防哨所与边境巡逻",
    camHeight:11.5,camPitch:-10,camYaw:0,ground:"desert",fog:"clear",rain:"none",snow:"none",illumination:"daylight",
    items:[
      {type:"fence",x:-8,y:0,z:32,yaw:0,scale:1.0},
      {type:"fence",x:0,y:0,z:32,yaw:0,scale:1.0},
      {type:"fence",x:8,y:0,z:32,yaw:0,scale:1.0},
      {type:"watchtower",x:-13,y:0,z:52,yaw:15,scale:1.0},
      {type:"suv_patrol",x:4.5,y:0,z:42,yaw:-22,scale:1.0},
      {type:"patrol_person",x:-2.2,y:0,z:38,yaw:10,scale:1.0},
      {type:"patrol_person",x:1.5,y:0,z:45,yaw:-15,scale:1.0},
      {type:"rock",x:11,y:0,z:36,yaw:30,scale:1.2},
      {type:"rock",x:-10,y:0,z:26,yaw:80,scale:0.9},
      {type:"drone",x:3.5,y:16,z:46,yaw:10,scale:1.0},
    ]
  },
  {
    id:"forest_tactical",name:"山地林区隐蔽与搜寻",
    camHeight:1.8,camPitch:-1,camYaw:0,ground:"forest",fog:"mist",rain:"light",snow:"none",illumination:"overcast",
    items:[
      {type:"tree",x:-4.5,y:0,z:16,yaw:10,scale:1.1},
      {type:"tree",x:4.2,y:0,z:18,yaw:45,scale:1.15},
      {type:"tree",x:-2.2,y:0,z:30,yaw:25,scale:1.25},
      {type:"tree",x:5.5,y:0,z:34,yaw:60,scale:1.1},
      {type:"bush",x:-1.8,y:0,z:15,yaw:20,scale:1.1},
      {type:"bush",x:2.2,y:0,z:21,yaw:75,scale:1.2},
      {type:"prone_person",x:-0.9,y:0,z:16,yaw:12,scale:1.0},
      {type:"camo_person",x:1.8,y:0,z:23,yaw:-18,scale:1.0},
      {type:"armored",x:-0.5,y:0,z:42,yaw:14,scale:1.0},
    ]
  },
  {
    id:"uav_pod_a2g",name:"无人机吊舱 · 空对地侦察",
    camHeight:85.0,camPitch:-34,camYaw:0,ground:"desert",fog:"clear",rain:"none",snow:"none",illumination:"daylight",
    items:[
      {type:"truck",x:-7,y:0,z:110,yaw:18,scale:1.0},
      {type:"armored",x:3,y:0,z:124,yaw:15,scale:1.0},
      {type:"tank",x:-2,y:0,z:142,yaw:12,scale:1.0},
      {type:"suv_patrol",x:12,y:0,z:105,yaw:-10,scale:1.0},
      {type:"building",x:-20,y:0,z:132,yaw:0,scale:1.2},
      {type:"radar_station",x:22,y:0,z:148,yaw:0,scale:1.0},
      {type:"patrol_person",x:7,y:0,z:116,yaw:25,scale:1.0},
      {type:"camo_person",x:-11,y:0,z:118,yaw:-30,scale:1.0},
      {type:"rock",x:15,y:0,z:128,yaw:40,scale:2.2},
    ]
  },
  {
    id:"uav_pod_a2a",name:"无人机吊舱 · 空对空搜跟",
    camHeight:80.0,camPitch:2,camYaw:0,ground:"air",fog:"clear",rain:"none",snow:"none",illumination:"daylight",
    items:[
      {type:"fixed_wing_uav",x:-6,y:82,z:55,yaw:28,scale:1.0},
      {type:"fixed_wing_uav",x:14,y:88,z:110,yaw:-35,scale:1.0},
      {type:"drone",x:2.5,y:79,z:24,yaw:15,scale:1.0},
      {type:"drone",x:-3.2,y:81.5,z:32,yaw:-20,scale:1.0},
      {type:"helicopter",x:-16,y:74,z:130,yaw:42,scale:1.0},
    ]
  },
  {
    id:"desert_convoy",name:"戈壁荒漠车队机动",
    camHeight:2.4,camPitch:-2,camYaw:0,ground:"desert",fog:"sandstorm",rain:"none",snow:"none",illumination:"daylight",
    items:[
      {type:"suv_patrol",x:-4,y:0,z:26,yaw:12,scale:1.0},
      {type:"armored",x:2.5,y:0,z:42,yaw:8,scale:1.0},
      {type:"tank",x:-2.5,y:0,z:62,yaw:10,scale:1.0},
      {type:"truck",x:6.5,y:0,z:80,yaw:6,scale:1.0},
      {type:"rock",x:-11,y:0,z:34,yaw:20,scale:1.6},
      {type:"rock",x:13,y:0,z:50,yaw:70,scale:1.9},
      {type:"helicopter",x:-8,y:24,z:75,yaw:22,scale:1.0},
    ]
  },
  {
    id:"snow_plateau",name:"雪地高原暴雪监控",
    camHeight:8.0,camPitch:-8,camYaw:0,ground:"snow",fog:"fog_moderate",rain:"none",snow:"heavy",illumination:"overcast",
    items:[
      {type:"watchtower",x:-11,y:0,z:48,yaw:20,scale:1.0},
      {type:"radar_station",x:13,y:0,z:62,yaw:0,scale:1.0},
      {type:"suv_patrol",x:-2,y:0,z:34,yaw:-15,scale:1.0},
      {type:"patrol_person",x:2.5,y:0,z:28,yaw:15,scale:1.0},
      {type:"prone_person",x:-4.5,y:0,z:24,yaw:5,scale:1.0},
      {type:"rock",x:8,y:0,z:36,yaw:50,scale:1.5},
      {type:"fence",x:0,y:0,z:40,yaw:0,scale:1.0},
    ]
  },
  {
    id:"urban_alley",name:"城镇街区雨夜环境",
    camHeight:2.2,camPitch:-2,camYaw:0,ground:"road",fog:"mist",rain:"moderate",snow:"none",illumination:"urban_night",
    items:[
      {type:"building",x:-9.5,y:0,z:26,yaw:0,scale:1.0},
      {type:"building",x:9.5,y:0,z:30,yaw:0,scale:1.05},
      {type:"building",x:-10,y:0,z:50,yaw:0,scale:1.15},
      {type:"building",x:10,y:0,z:54,yaw:0,scale:1.1},
      {type:"car",x:-2.2,y:0,z:20,yaw:4,scale:1.0},
      {type:"truck",x:2.4,y:0,z:38,yaw:178,scale:1.0},
      {type:"person",x:-4.5,y:0,z:18,yaw:20,scale:1.0},
      {type:"camo_person",x:4.6,y:0,z:28,yaw:-35,scale:1.0},
      {type:"drone",x:0.5,y:12,z:32,yaw:10,scale:1.0},
    ]
  },
  {
    id:"sea_coast",name:"海防大雾 · 船只与快艇",
    camHeight:10.0,camPitch:-7,camYaw:0,ground:"sea",fog:"fog_moderate",rain:"none",snow:"none",illumination:"overcast",
    items:[
      {type:"speedboat",x:-4,y:0,z:42,yaw:32,scale:1.0},
      {type:"ship",x:10,y:0,z:110,yaw:-22,scale:1.05},
      {type:"speedboat",x:18,y:0,z:75,yaw:-40,scale:1.0},
      {type:"radar_station",x:-20,y:0,z:48,yaw:10,scale:1.0},
      {type:"watchtower",x:-16,y:0,z:36,yaw:15,scale:1.0},
      {type:"fixed_wing_uav",x:-6,y:36,z:95,yaw:25,scale:1.0},
    ]
  }
];

function computeAtmosphere(fogId,rainId,snowId){
  const fog=STAGE3D_FOG_LEVELS.find(x=>x.id===fogId)||STAGE3D_FOG_LEVELS[0];
  const rain=STAGE3D_RAIN_LEVELS.find(x=>x.id===rainId)||STAGE3D_RAIN_LEVELS[0];
  const snow=STAGE3D_SNOW_LEVELS.find(x=>x.id===snowId)||STAGE3D_SNOW_LEVELS[0];
  const betaFog=3.912/Math.max(10,fog.visM);
  const betaRain=Number.isFinite(rain.visM)?(3.912/rain.visM):0;
  const betaSnow=Number.isFinite(snow.visM)?(3.912/snow.visM):0;
  const betaTotal=betaFog+betaRain+betaSnow;
  const effVisM=3.912/Math.max(1e-6,betaTotal);
  // Three.js FogExp2 attenuation is exp(-(d*density)^2); calibrate so ~95% contrast loss occurs near effVisM
  const fogDensity=Math.min(0.065,1.73/Math.max(18,effVisM));
  return {fog,rain,snow,betaTotal,effVisM,fogDensity};
}

function createStage3DState(init={}){
  const preset=STAGE3D_PRESETS[0];
  let nextId=1;
  return {
    open:Boolean(init.open),
    mode:"director",
    illumination:init.illumination||preset.illumination||"daylight",
    fog:preset.fog||"clear",
    rain:preset.rain||"none",
    snow:preset.snow||"none",
    autoSim:true,
    refocus:false,
    simSize:256,
    fovDeg:init.fovDeg||14,
    camHeight:preset.camHeight,
    camPitch:preset.camPitch,
    camYaw:preset.camYaw,
    ground:preset.ground,
    selectedId:null,
    nextId:preset.items.length+1,
    customTemplates:{},
    items:preset.items.map(it=>({id:nextId++,...it})),
  };
}

const _stage3dGlbCache=new Map();

function _loadBundledGlb(THREE,GLTFLoader,type){
  if(_stage3dGlbCache.has(type))return _stage3dGlbCache.get(type);
  const cat=STAGE3D_CATALOG.find(c=>c.type===type);
  if(!cat?.glb)return Promise.resolve(null);
  const loader=new GLTFLoader();
  const promise=new Promise(resolve=>{
    loader.load(cat.glb,gltf=>{
      const root=gltf.scene;
      root.traverse(obj=>{
        if(obj.isMesh){obj.castShadow=true;obj.receiveShadow=true;}
      });
      resolve(root);
    },undefined,()=>resolve(null));
  });
  _stage3dGlbCache.set(type,promise);
  return promise;
}

function _normalizeImportedObject(THREE,root,targetHeight=2.0){
  const box=new THREE.Box3().setFromObject(root);
  const size=new THREE.Vector3();
  const center=new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);
  const maxDim=Math.max(size.x,size.y,size.z,1e-4);
  const scale=(maxDim>20||maxDim<0.2)?(targetHeight/maxDim):1.0;
  const holder=new THREE.Group();
  root.position.set(-center.x,-box.min.y,-center.z);
  root.scale.multiplyScalar(scale);
  root.traverse(obj=>{
    if(obj.isMesh){
      obj.castShadow=true;obj.receiveShadow=true;
      if(!obj.material)obj.material=new THREE.MeshStandardMaterial({color:0xd8e2ec,roughness:0.7,metalness:0.05});
    }
  });
  holder.add(root);
  return holder;
}

function _stageEnvPalette(illum,ground,atm){
  const night=["urban_night","full_moon","quarter_moon","starlight","overcast_starlight"].includes(illum);
  const twilight=illum==="twilight";
  const overcast=illum==="overcast"||atm.rain.count>0||atm.snow.count>0||atm.fog.visM<=500;
  let sky=0x9ec5e8,fog=0xc8ddf0,sunColor=0xfff8eb,sunInt=1.45,ambInt=0.58,gnd=0x6f8068;
  if(overcast&&!night&&!twilight){sky=0xb8c3cd;fog=0xc9d2da;sunColor=0xf1f5f9;sunInt=0.82;ambInt=0.78;gnd=0x6c776b;}
  else if(twilight){sky=0x443b57;fog=0x6e595a;sunColor=0xffb380;sunInt=0.85;ambInt=0.38;gnd=0x423e3a;}
  else if(night){sky=0x0b1324;fog=0x131d31;sunColor=0x8cb8ff;sunInt=0.45;ambInt=0.22;gnd=0x151e28;}

  if(ground==="sea")gnd=night?0x0e1f34:twilight?0x273b54:0x366994;
  else if(ground==="road")gnd=night?0x1b2028:twilight?0x3e3d3d:0x687076;
  else if(ground==="forest")gnd=night?0x121d16:twilight?0x2e392b:0x52694a;
  else if(ground==="desert")gnd=night?0x29241c:twilight?0x6e5742:0xb99d73;
  else if(ground==="snow")gnd=night?0x2e3947:twilight?0x8a8792:0xdce4ec;
  else if(ground==="air")gnd=night?0x0d1729:twilight?0x3b3d52:0x7aa4c9;

  if(atm.fog.tint&&!night){fog=atm.fog.tint;sky=atm.fog.tint;}
  if(atm.snow.count>0&&!night){fog=0xdce4ec;sky=0xd2dce6;}
  return {night,sky,fog,fogDensity:atm.fogDensity,sunColor,sunInt,ambInt,gnd};
}

function mountDirectorStage3D(container,state,options={}){
  const bundle=typeof window!=="undefined"?window.THREE_STAGE:null;
  const wrap=document.createElement("div");
  wrap.className="stage3dWrap";
  if(!bundle){
    wrap.textContent="未加载本地 Three.js 渲染模块（/vendor/three-stage-bundle.js）。";
    container.append(wrap);
    return {redraw(){}};
  }
  const {THREE,GLTFLoader,OBJLoader,OrbitControls}=bundle;

  // --- Toolbar ---
  const bar=document.createElement("div");
  bar.className="stage3dBar";

  const presetSel=document.createElement("select");
  presetSel.title="一键切换 3D 仿真场景预设";
  presetSel.add(new Option("场景预设…",""));
  for(const pr of STAGE3D_PRESETS)presetSel.add(new Option(pr.name,pr.id));

  const addSel=document.createElement("select");
  addSel.title="向 3D 空间添加模型";
  addSel.add(new Option("＋ 添加模型…",""));
  for(const grp of [...new Set(STAGE3D_CATALOG.map(c=>c.group))]){
    const og=document.createElement("optgroup");
    og.label=grp;
    for(const c of STAGE3D_CATALOG.filter(x=>x.group===grp))og.append(new Option(`＋ ${c.name}`,c.type));
    addSel.append(og);
  }

  const importInput=document.createElement("input");
  importInput.type="file";importInput.accept=".glb,.gltf,.obj";importInput.hidden=true;
  const importBtn=document.createElement("button");
  importBtn.type="button";importBtn.textContent="导入精细 GLB/OBJ";
  importBtn.title="导入外部三视图生成的精细 .glb / .gltf / .obj 模型";
  importBtn.onclick=()=>importInput.click();

  const platSel=document.createElement("select");
  platSel.title="快速切换载台与吊舱机位";
  platSel.add(new Option("载台机位…",""));
  for(const pl of STAGE3D_PLATFORMS)platSel.add(new Option(pl.name,pl.id));

  const groundSel=document.createElement("select");
  for(const [k,v] of [["forest","山地林地"],["desert","戈壁荒漠"],["snow","雪地高原"],["road","城镇道路"],["sea","海面海防"],["air","高空空域"]]){
    groundSel.add(new Option("地表："+v,k));
  }
  groundSel.value=state.ground;

  const fogSel=document.createElement("select");
  for(const f of STAGE3D_FOG_LEVELS)fogSel.add(new Option("雾："+f.name,f.id));
  fogSel.value=state.fog||"clear";

  const rainSel=document.createElement("select");
  for(const r of STAGE3D_RAIN_LEVELS)rainSel.add(new Option("雨："+r.name,r.id));
  rainSel.value=state.rain||"none";

  const snowSel=document.createElement("select");
  for(const s of STAGE3D_SNOW_LEVELS)snowSel.add(new Option("雪："+s.name,s.id));
  snowSel.value=state.snow||"none";

  const illumSel=document.createElement("select");
  for(const [k,v] of [["daylight","日光"],["overcast","阴天"],["twilight","黄昏"],["urban_night","城市夜景"],["full_moon","满月夜"],["starlight","星光夜"]]){
    illumSel.add(new Option("照明："+v,k));
  }
  illumSel.value=state.illumination;

  const modeBtn=document.createElement("button");
  modeBtn.type="button";
  const updateModeBtn=()=>{modeBtn.textContent=state.mode==="director"?"切到镜头机位":"切回 3D 场景视角";};

  bar.append(presetSel,addSel,importBtn,importInput,platSel,groundSel,fogSel,rainSel,snowSel,illumSel,modeBtn);

  // --- Split Main Area: Left 3D Scene + Right Live Optical Simulation Result ---
  const split=document.createElement("div");
  split.className="stage3dSplit";

  const leftPane=document.createElement("div");
  leftPane.className="stage3dLeft";

  const viewport=document.createElement("div");
  viewport.className="stage3dViewport";
  const W=660,H=420;
  const renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,2));
  renderer.setSize(W,H,false);
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=THREE.PCFSoftShadowMap;
  renderer.toneMapping=THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure=1.05;
  renderer.domElement.className="stage3dCanvas";
  viewport.append(renderer.domElement);

  const hud=document.createElement("div");
  hud.className="stage3dHud";
  viewport.append(hud);

  const reticle=document.createElement("div");
  reticle.className="stage3dReticle";
  reticle.hidden=true;
  viewport.append(reticle);

  const props=document.createElement("div");
  props.className="stage3dProps";
  leftPane.append(viewport,props);

  // --- Right Pane: Live Optical Simulation Output ---
  const rightPane=document.createElement("div");
  rightPane.className="stage3dSimPane";

  const simHead=document.createElement("div");
  simHead.className="stage3dSimHead";
  const simTitle=document.createElement("strong");
  simTitle.textContent="实时光学成像仿真";

  const autoLbl=document.createElement("label");
  const autoChk=document.createElement("input");
  autoChk.type="checkbox";autoChk.checked=state.autoSim!==false;
  autoChk.onchange=()=>{state.autoSim=autoChk.checked;if(state.autoSim)scheduleSim(50);};
  autoLbl.append(autoChk," 自动");

  const refocusLbl=document.createElement("label");
  const refocusChk=document.createElement("input");
  refocusChk.type="checkbox";refocusChk.checked=Boolean(state.refocus);
  refocusChk.onchange=()=>{state.refocus=refocusChk.checked;scheduleSim(50);};
  refocusLbl.append(refocusChk," 自动对焦");

  const refreshBtn=document.createElement("button");
  refreshBtn.type="button";refreshBtn.className="primary";refreshBtn.textContent="立即仿真";

  const dlBtn=document.createElement("button");
  dlBtn.type="button";dlBtn.textContent="存 PNG";dlBtn.disabled=true;

  simHead.append(simTitle,autoLbl,refocusLbl,refreshBtn,dlBtn);

  const simStatus=document.createElement("div");
  simStatus.className="stage3dSimStatus";
  simStatus.textContent="正在准备实时光学仿真…";

  const simImgWrap=document.createElement("div");
  simImgWrap.className="stage3dSimImgWrap";
  const simImg=document.createElement("img");
  simImg.alt="实时光学仿真结果";
  simImgWrap.append(simImg);

  const simMetrics=document.createElement("div");
  simMetrics.className="stage3dSimMetrics";

  rightPane.append(simHead,simStatus,simImgWrap,simMetrics);
  split.append(leftPane,rightPane);
  wrap.append(bar,split);
  container.append(wrap);

  // --- Three.js Scene ---
  const scene=new THREE.Scene();
  const directorCam=new THREE.PerspectiveCamera(48,W/H,0.2,1000);
  directorCam.position.set(-22,18,-14);

  const optCam=new THREE.PerspectiveCamera(Math.max(6,Math.min(130,(state.fovDeg||14)*2)),1.0,0.4,800);
  const camHelper=new THREE.CameraHelper(optCam);
  scene.add(optCam,camHelper);

  const camRigMesh=new THREE.Mesh(
    new THREE.BoxGeometry(0.8,0.6,1.1),
    new THREE.MeshStandardMaterial({color:0x1e3a5f,roughness:0.4,metalness:0.5})
  );
  scene.add(camRigMesh);

  const controls=new OrbitControls(directorCam,renderer.domElement);
  controls.enableDamping=true;controls.dampingFactor=0.08;
  controls.target.set(0,2,36);
  controls.maxPolarAngle=Math.PI/2-0.02;
  controls.minDistance=3;controls.maxDistance=360;

  const hemiLight=new THREE.HemisphereLight(0xdbeafe,0x475569,0.65);
  scene.add(hemiLight);
  const sunLight=new THREE.DirectionalLight(0xfff8eb,1.45);
  sunLight.position.set(-40,70,-30);
  sunLight.castShadow=true;
  sunLight.shadow.mapSize.set(1024,1024);
  sunLight.shadow.camera.near=5;sunLight.shadow.camera.far=320;
  sunLight.shadow.camera.left=-110;sunLight.shadow.camera.right=110;
  sunLight.shadow.camera.top=110;sunLight.shadow.camera.bottom=-110;
  sunLight.shadow.bias=-0.0005;
  scene.add(sunLight);

  const groundMat=new THREE.MeshStandardMaterial({color:0x52694a,roughness:0.92,metalness:0.0});
  const groundMesh=new THREE.Mesh(new THREE.PlaneGeometry(1200,1200),groundMat);
  groundMesh.rotation.x=-Math.PI/2;groundMesh.position.set(0,0,220);groundMesh.receiveShadow=true;
  scene.add(groundMesh);

  const roadMesh=new THREE.Mesh(new THREE.PlaneGeometry(9.0,500),new THREE.MeshStandardMaterial({color:0x475569,roughness:0.88}));
  roadMesh.rotation.x=-Math.PI/2;roadMesh.position.set(0,0.02,200);roadMesh.receiveShadow=true;
  scene.add(roadMesh);

  const gridHelper=new THREE.GridHelper(240,48,0x3b82f6,0x94a3b8);
  gridHelper.position.set(0,0.03,100);gridHelper.material.opacity=0.25;gridHelper.material.transparent=true;
  scene.add(gridHelper);

  const starGeo=new THREE.BufferGeometry();
  const starPos=[];
  for(let i=0;i<220;i++){
    const a=(i*137.5)*Math.PI/180,elev=0.10+((i*31)%100)/100*0.78,r=450;
    starPos.push(Math.cos(a)*Math.cos(elev)*r,Math.sin(elev)*r,Math.sin(a)*Math.cos(elev)*r);
  }
  starGeo.setAttribute("position",new THREE.Float32BufferAttribute(starPos,3));
  const starPoints=new THREE.Points(starGeo,new THREE.PointsMaterial({color:0xe0f2fe,size:1.6,sizeAttenuation:false}));
  scene.add(starPoints);

  // Weather particle layers (Rain LineSegments & Snow Points)
  let rainMesh=null,snowMesh=null,lastRainId="",lastSnowId="";
  function syncPrecipMeshes(atm){
    if(atm.rain.id!==lastRainId){
      if(rainMesh){scene.remove(rainMesh);rainMesh.geometry.dispose();rainMesh.material.dispose();rainMesh=null;}
      lastRainId=atm.rain.id;
      if(atm.rain.count>0){
        const pos=new Float32Array(atm.rain.count*6);
        let seed=4219;
        const rnd=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296;};
        for(let i=0;i<atm.rain.count;i++){
          const x=(rnd()-0.5)*90;
          const y=rnd()*Math.max(36,state.camHeight+24);
          const z=1.5+rnd()*135;
          const slant=atm.rain.len*0.22;
          const idx=i*6;
          pos[idx]=x;pos[idx+1]=y;pos[idx+2]=z;
          pos[idx+3]=x+slant;pos[idx+4]=y-atm.rain.len;pos[idx+5]=z;
        }
        const geo=new THREE.BufferGeometry();
        geo.setAttribute("position",new THREE.BufferAttribute(pos,3));
        const mat=new THREE.LineBasicMaterial({color:0xdbeafe,transparent:true,opacity:atm.rain.opacity});
        rainMesh=new THREE.LineSegments(geo,mat);
        scene.add(rainMesh);
      }
    }
    if(atm.snow.id!==lastSnowId){
      if(snowMesh){scene.remove(snowMesh);snowMesh.geometry.dispose();snowMesh.material.dispose();snowMesh=null;}
      lastSnowId=atm.snow.id;
      if(atm.snow.count>0){
        const pos=new Float32Array(atm.snow.count*3);
        let seed=9187;
        const rnd=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296;};
        for(let i=0;i<atm.snow.count;i++){
          pos[i*3]=(rnd()-0.5)*95;
          pos[i*3+1]=rnd()*Math.max(36,state.camHeight+24);
          pos[i*3+2]=1.2+rnd()*130;
        }
        const geo=new THREE.BufferGeometry();
        geo.setAttribute("position",new THREE.BufferAttribute(pos,3));
        const mat=new THREE.PointsMaterial({color:0xf8fafc,size:atm.snow.size,sizeAttenuation:false,transparent:true,opacity:atm.snow.opacity});
        snowMesh=new THREE.Points(geo,mat);
        scene.add(snowMesh);
      }
    }
  }

  const selRing=new THREE.Mesh(
    new THREE.RingGeometry(0.9,1.15,28),
    new THREE.MeshBasicMaterial({color:0xf59e0b,side:THREE.DoubleSide})
  );
  selRing.rotation.x=-Math.PI/2;selRing.position.y=0.05;selRing.visible=false;
  scene.add(selRing);

  const objectsGroup=new THREE.Group();
  scene.add(objectsGroup);
  const meshMap=new Map();

  function computeSlantRange(item){
    if(!item)return 20;
    return Math.max(0.5,Math.hypot(item.x,item.y-state.camHeight,item.z));
  }

  function syncOptCamera(){
    optCam.fov=Math.max(6,Math.min(130,(state.fovDeg||14)*2));
    optCam.position.set(0,state.camHeight,0);
    const yaw=state.camYaw*Math.PI/180,pitch=state.camPitch*Math.PI/180;
    const look=new THREE.Vector3(
      Math.sin(yaw)*Math.cos(pitch)*40,
      state.camHeight+Math.sin(pitch)*40,
      Math.cos(yaw)*Math.cos(pitch)*40
    );
    optCam.lookAt(look);
    optCam.updateProjectionMatrix();
    optCam.updateMatrixWorld();
    camHelper.update();
    camRigMesh.position.copy(optCam.position);
    camRigMesh.lookAt(look);
  }

  function syncEnvironment(){
    const atm=computeAtmosphere(state.fog,state.rain,state.snow);
    const pal=_stageEnvPalette(state.illumination,state.ground,atm);
    scene.background=new THREE.Color(pal.sky);
    scene.fog=new THREE.FogExp2(pal.fog,pal.fogDensity);
    groundMat.color.setHex(pal.gnd);
    groundMesh.visible=state.ground!=="air";
    roadMesh.visible=state.ground==="road";
    sunLight.color.setHex(pal.sunColor);sunLight.intensity=pal.sunInt;
    hemiLight.intensity=pal.ambInt;
    starPoints.visible=pal.night&&atm.fog.visM>1000&&atm.rain.count===0&&atm.snow.count===0;
    syncPrecipMeshes(atm);
    return atm;
  }

  function syncItemTransform(item,obj){
    obj.position.set(item.x,item.y,item.z);
    obj.rotation.set(0,(item.yaw||0)*Math.PI/180,0);
    const s=item.scale||1;
    obj.scale.set(s,s,s);
    if(item.id===state.selectedId){
      selRing.visible=true;
      selRing.position.set(item.x,Math.max(0.05,item.y),item.z);
      const r=Math.max(0.8,s*(item.type==="ship"?7:item.type==="building"||item.type==="helicopter"?4.5:item.type==="tank"||item.type==="armored"||item.type==="truck"?3.2:item.type==="car"||item.type==="suv_patrol"?2.2:1.1));
      selRing.scale.set(r,r,1);
    }
  }

  let loadedCount=0;
  async function spawnItemMesh(item){
    let proto=null;
    if(item.customKey&&state.customTemplates[item.customKey]){
      proto=state.customTemplates[item.customKey];
    }else{
      proto=await _loadBundledGlb(THREE,GLTFLoader,item.type);
    }
    if(!proto||!state.items.some(x=>x.id===item.id))return;
    const clone=proto.clone(true);
    clone.userData.itemId=item.id;
    clone.traverse(o=>{o.userData.itemId=item.id;});
    syncItemTransform(item,clone);
    objectsGroup.add(clone);
    meshMap.set(item.id,clone);
    loadedCount++;
    renderOnce();
    if(loadedCount>=state.items.length)scheduleSim(250);
  }

  function rebuildAllMeshes(){
    for(const obj of meshMap.values())objectsGroup.remove(obj);
    meshMap.clear();
    loadedCount=0;
    selRing.visible=false;
    for(const item of state.items)spawnItemMesh(item);
  }

  function frameDirectorForPreset(){
    const avgZ=state.items.length?state.items.reduce((s,i)=>s+i.z,0)/state.items.length:35;
    const avgY=state.items.length?state.items.reduce((s,i)=>s+i.y,0)/state.items.length:2;
    controls.target.set(0,Math.max(1,avgY),avgZ*0.75);
    directorCam.position.set(-Math.max(20,avgZ*0.45),Math.max(16,state.camHeight+12),Math.max(-18,avgZ*0.15-24));
    controls.update();
  }

  function renderOnce(opts={}){
    const isCam=opts.forceCamera||state.mode==="camera";
    const clean=Boolean(opts.clean);
    const atm=syncEnvironment();
    syncOptCamera();
    gridHelper.visible=!clean&&!isCam&&state.ground!=="air";
    camHelper.visible=!clean&&!isCam;
    camRigMesh.visible=!clean&&!isCam;
    selRing.visible=!clean&&!isCam&&state.selectedId!=null&&meshMap.has(state.selectedId);
    reticle.hidden=clean||!isCam;
    if(selRing.visible){
      const sel=state.items.find(x=>x.id===state.selectedId);
      if(sel)syncItemTransform(sel,meshMap.get(sel.id));
    }
    const activeCam=isCam?optCam:directorCam;
    if(isCam&&!opts.square){
      optCam.aspect=W/H;optCam.updateProjectionMatrix();
    }
    renderer.render(scene,activeCam);
    if(!clean){
      const sel=state.items.find(x=>x.id===state.selectedId);
      const rngTxt=sel?` · 斜距 ${computeSlantRange(sel).toFixed(1)}m`:"";
      const visTxt=atm.effVisM>=1000?`${(atm.effVisM/1000).toFixed(1)}km`:`${Math.round(atm.effVisM)}m`;
      hud.textContent=isCam
        ?`镜头/吊舱机位 · 高 ${state.camHeight.toFixed(1)}m · 俯仰 ${state.camPitch.toFixed(1)}° · 能见度 ${visTxt}${rngTxt}`
        :`3D 场景视角 · 能见度 ${visTxt}${rngTxt}`;
    }
  }

  // --- Real-time inline optical simulation inside 3D 仿真 ---
  let simTimer=null,simSeq=0,lastSimUrl="";
  function scheduleSim(delayMs=450){
    if(!state.autoSim&&delayMs>100)return;
    clearTimeout(simTimer);
    simTimer=setTimeout(()=>runLiveOpticalSim(),delayMs);
  }

  async function runLiveOpticalSim(){
    if(typeof options.onSimulateFrame!=="function")return;
    const seq=++simSeq;
    // Capture clean 384x384 optical camera view
    renderer.setSize(384,384,false);
    optCam.aspect=1.0;optCam.updateProjectionMatrix();
    renderOnce({forceCamera:true,clean:true,square:true});
    const pngB64=renderer.domElement.toDataURL("image/png");
    renderer.setSize(W,H,false);
    renderOnce();

    const sel=state.items.find(it=>it.id===state.selectedId);
    const slantM=sel?computeSlantRange(sel):(state.items.length?Math.min(...state.items.map(computeSlantRange)):25);
    const atm=computeAtmosphere(state.fog,state.rain,state.snow);
    simStatus.textContent="正在实时光学追迹（畸变 + 照度 + 空变 PSF + 暗光噪声）…";
    try{
      const data=await options.onSimulateFrame({
        pngB64,
        objectDistanceM:Number(slantM.toFixed(2)),
        illumination:state.illumination,
        refocus:Boolean(state.refocus),
        imageSizePx:state.simSize||256,
      });
      if(seq!==simSeq||!data)return;
      lastSimUrl=data.simulated_png_b64||"";
      if(lastSimUrl){simImg.src=lastSimUrl;dlBtn.disabled=false;}
      const visTxt=atm.effVisM>=1000?`${(atm.effVisM/1000).toFixed(1)} km`:`${Math.round(atm.effVisM)} m`;
      const s=data.summary||{};
      const il=data.illumination_simulation;
      const d=data.distance_simulation;
      simStatus.textContent=`实时已更新 · 斜距 ${slantM.toFixed(1)} m · 综合能见度 ${visTxt}${d?.refocus_for_distance?" · 已自动对焦":""}`;
      const rows=[
        `像面 ${Number(data.sensor_width_mm||0).toFixed(2)}×${Number(data.sensor_height_mm||0).toFixed(2)} mm · 像元 ${Number(data.pixel_pitch_um||0).toFixed(1)} μm`,
        `畸变 ${Number(s.max_distortion_pct||0).toFixed(2)}% · 边缘照度 ${s.corner_illumination_pct==null?"—":Number(s.corner_illumination_pct).toFixed(1)+"%"}`,
        `中心/边缘 Strehl ${s.center_strehl==null?"—":Number(s.center_strehl).toFixed(3)} / ${s.edge_strehl==null?"—":Number(s.edge_strehl).toFixed(3)}`,
      ];
      if(il){
        const luxTxt=il.scene_lux<0.01?il.scene_lux.toExponential(1):Number(il.scene_lux).toFixed(2);
        rows.push(`照度 ${luxTxt} lux · SNR ${Number(il.mean_snr_db).toFixed(1)} dB · AGC ${Number(il.gain_applied).toFixed(1)}×`);
      }
      simMetrics.replaceChildren(...rows.map(t=>{const p=document.createElement("div");p.textContent=t;return p;}));
    }catch(err){
      if(seq!==simSeq)return;
      simStatus.textContent="实时仿真失败："+(err?.message||err);
    }
  }

  refreshBtn.onclick=()=>runLiveOpticalSim();
  dlBtn.onclick=()=>{
    if(!lastSimUrl)return;
    const a=document.createElement("a");a.href=lastSimUrl;a.download="3d_optical_sim.png";a.click();
  };

  // --- Raycast select & drag ---
  const raycaster=new THREE.Raycaster();
  const pointer=new THREE.Vector2();
  let dragItem=null;
  const dragPlane=new THREE.Plane(new THREE.Vector3(0,1,0),0);
  const dragOffset=new THREE.Vector3();

  function setPointer(ev){
    const r=renderer.domElement.getBoundingClientRect();
    pointer.x=((ev.clientX-r.left)/r.width)*2-1;
    pointer.y=-((ev.clientY-r.top)/r.height)*2+1;
  }

  renderer.domElement.addEventListener("pointerdown",ev=>{
    if(state.mode!=="director"||ev.button!==0||ev.shiftKey)return;
    setPointer(ev);
    raycaster.setFromCamera(pointer,directorCam);
    const hits=raycaster.intersectObjects(objectsGroup.children,true);
    if(hits.length){
      const id=hits[0].object.userData.itemId;
      const item=state.items.find(x=>x.id===id);
      if(item){
        state.selectedId=id;dragItem=item;controls.enabled=false;
        dragPlane.set(new THREE.Vector3(0,1,0),-item.y);
        const hitPt=new THREE.Vector3();
        if(raycaster.ray.intersectPlane(dragPlane,hitPt))dragOffset.set(item.x-hitPt.x,0,item.z-hitPt.z);
        syncInspector();renderOnce();
      }
    }
  });

  renderer.domElement.addEventListener("pointermove",ev=>{
    if(!dragItem)return;
    setPointer(ev);
    raycaster.setFromCamera(pointer,directorCam);
    const hitPt=new THREE.Vector3();
    if(raycaster.ray.intersectPlane(dragPlane,hitPt)){
      dragItem.x=Number((hitPt.x+dragOffset.x).toFixed(1));
      dragItem.z=Number(Math.max(1.0,hitPt.z+dragOffset.z).toFixed(1));
      const obj=meshMap.get(dragItem.id);
      if(obj)syncItemTransform(dragItem,obj);
      syncInspector();renderOnce();
    }
  });

  window.addEventListener("pointerup",()=>{
    if(dragItem){dragItem=null;controls.enabled=true;scheduleSim(350);}
  });

  controls.addEventListener("change",()=>{if(state.mode==="director")renderOnce();});

  // --- Inspector ---
  function mkNum(label,val,step,onChange){
    const l=document.createElement("label");
    l.textContent=label;
    const inp=document.createElement("input");
    inp.type="number";inp.step=String(step);inp.value=String(val);
    inp.oninput=()=>{const v=inp.valueAsNumber;if(Number.isFinite(v)){onChange(v);renderOnce();scheduleSim(450);}};
    l.append(inp);
    return l;
  }

  function syncInspector(){
    props.replaceChildren();
    const sel=state.items.find(it=>it.id===state.selectedId);
    if(sel){
      const cat=STAGE3D_CATALOG.find(c=>c.type===sel.type);
      const tag=document.createElement("strong");
      tag.textContent=`已选：${sel.label||cat?.name||sel.type}（斜距 ${computeSlantRange(sel).toFixed(1)}m）`;
      props.append(
        tag,
        mkNum("前距 Z(m)",sel.z,1,v=>{sel.z=Math.max(0.5,v);const o=meshMap.get(sel.id);if(o)syncItemTransform(sel,o);}),
        mkNum("横向 X(m)",sel.x,0.5,v=>{sel.x=v;const o=meshMap.get(sel.id);if(o)syncItemTransform(sel,o);}),
        mkNum("高度 Y(m)",sel.y,0.5,v=>{sel.y=Math.max(0,v);const o=meshMap.get(sel.id);if(o)syncItemTransform(sel,o);}),
        mkNum("朝向 °",sel.yaw||0,5,v=>{sel.yaw=v;const o=meshMap.get(sel.id);if(o)syncItemTransform(sel,o);}),
        mkNum("缩放",sel.scale||1,0.1,v=>{sel.scale=Math.max(0.1,v);const o=meshMap.get(sel.id);if(o)syncItemTransform(sel,o);}),
      );
      const del=document.createElement("button");
      del.type="button";del.textContent="删除";
      del.onclick=()=>{
        const o=meshMap.get(sel.id);if(o)objectsGroup.remove(o);meshMap.delete(sel.id);
        state.items=state.items.filter(x=>x.id!==sel.id);
        state.selectedId=state.items[0]?.id??null;
        syncInspector();renderOnce();scheduleSim(250);
      };
      props.append(del);
    }else{
      const hint=document.createElement("span");
      hint.textContent="点击模型选中拖拽；";
      props.append(hint);
    }
    props.append(
      mkNum("机位高(m)",state.camHeight,1,v=>{state.camHeight=Math.max(0.3,v);}),
      mkNum("俯仰 °",Number(state.camPitch.toFixed(1)),1,v=>{state.camPitch=Math.max(-85,Math.min(60,v));}),
      mkNum("偏航 °",Number(state.camYaw.toFixed(1)),1,v=>{state.camYaw=Math.max(-180,Math.min(180,v));}),
    );
  }

  // --- Toolbar Events ---
  presetSel.onchange=()=>{
    const pr=STAGE3D_PRESETS.find(x=>x.id===presetSel.value);
    if(!pr)return;
    let nid=1;
    state.camHeight=pr.camHeight;state.camPitch=pr.camPitch;state.camYaw=pr.camYaw;
    state.ground=pr.ground;state.fog=pr.fog||"clear";state.rain=pr.rain||"none";state.snow=pr.snow||"none";
    state.illumination=pr.illumination||"daylight";
    groundSel.value=state.ground;fogSel.value=state.fog;rainSel.value=state.rain;snowSel.value=state.snow;illumSel.value=state.illumination;
    state.items=pr.items.map(it=>({id:nid++,...it}));
    state.nextId=nid;state.selectedId=state.items[0]?.id??null;
    presetSel.value="";
    rebuildAllMeshes();frameDirectorForPreset();syncInspector();renderOnce();
  };

  addSel.onchange=()=>{
    const c=STAGE3D_CATALOG.find(x=>x.type===addSel.value);
    if(!c)return;
    const item={id:state.nextId++,type:c.type,x:Number(((Math.random()-0.5)*6).toFixed(1)),y:c.defaultY,z:c.defaultZ,yaw:0,scale:1.0};
    state.items.push(item);state.selectedId=item.id;
    addSel.value="";
    spawnItemMesh(item);syncInspector();
  };

  platSel.onchange=()=>{
    const pl=STAGE3D_PLATFORMS.find(x=>x.id===platSel.value);
    if(!pl)return;
    state.camHeight=pl.camHeight;state.camPitch=pl.camPitch;state.camYaw=pl.camYaw;
    platSel.value="";
    syncInspector();renderOnce();scheduleSim(200);
  };

  groundSel.onchange=()=>{state.ground=groundSel.value;renderOnce();scheduleSim(200);};
  fogSel.onchange=()=>{state.fog=fogSel.value;renderOnce();scheduleSim(200);};
  rainSel.onchange=()=>{state.rain=rainSel.value;renderOnce();scheduleSim(200);};
  snowSel.onchange=()=>{state.snow=snowSel.value;renderOnce();scheduleSim(200);};
  illumSel.onchange=()=>{state.illumination=illumSel.value;renderOnce();scheduleSim(200);};

  importInput.onchange=()=>{
    const file=importInput.files?.[0];
    if(!file)return;
    const ext=file.name.split(".").pop().toLowerCase();
    const key="custom_"+Date.now();
    const label=file.name.replace(/\.[^.]+$/,"").slice(0,18);
    const finish=root=>{
      const norm=_normalizeImportedObject(THREE,root,2.0);
      state.customTemplates[key]=norm;
      const item={id:state.nextId++,type:"custom",customKey:key,label,x:0,y:0,z:22,yaw:0,scale:1.0};
      state.items.push(item);state.selectedId=item.id;
      spawnItemMesh(item);syncInspector();
    };
    const reader=new FileReader();
    if(ext==="obj"){
      reader.onload=()=>{
        try{finish(new OBJLoader().parse(String(reader.result||"")));}
        catch(e){alert("OBJ 模型解析失败："+e.message);}
      };
      reader.readAsText(file);
    }else{
      reader.onload=()=>{
        new GLTFLoader().parse(reader.result,"",gltf=>finish(gltf.scene),err=>alert("GLB/GLTF 模型解析失败："+err));
      };
      reader.readAsArrayBuffer(file);
    }
    importInput.value="";
  };

  modeBtn.onclick=()=>{
    state.mode=state.mode==="director"?"camera":"director";
    controls.enabled=state.mode==="director";
    updateModeBtn();renderOnce();
  };
  updateModeBtn();

  rebuildAllMeshes();
  frameDirectorForPreset();
  syncInspector();
  renderOnce();
  return {redraw:renderOnce,simulate:runLiveOpticalSim};
}

if(typeof module!=="undefined"&&module.exports){
  module.exports={
    STAGE3D_CATALOG,STAGE3D_PLATFORMS,STAGE3D_PRESETS,
    STAGE3D_FOG_LEVELS,STAGE3D_RAIN_LEVELS,STAGE3D_SNOW_LEVELS,
    computeAtmosphere,createStage3DState,
  };
}
