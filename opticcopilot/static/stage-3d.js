"use strict";

// Offline WebGL (Three.js) 3D Whitebox Director Stage (3D 白模导演台) for OpticcoPilot image_simulation.
// Loads bundled .glb models from /sim_models/ and supports importing external .glb / .gltf / .obj files.

const STAGE3D_CATALOG=[
  {type:"person",name:"行人",glb:"/sim_models/person.glb",defaultZ:18,defaultY:0},
  {type:"camo_person",name:"迷彩人",glb:"/sim_models/camo_person.glb",defaultZ:24,defaultY:0},
  {type:"car",name:"轿车",glb:"/sim_models/car.glb",defaultZ:28,defaultY:0},
  {type:"armored",name:"装甲车",glb:"/sim_models/armored.glb",defaultZ:42,defaultY:0},
  {type:"ship",name:"船只",glb:"/sim_models/ship.glb",defaultZ:95,defaultY:0},
  {type:"drone",name:"无人机",glb:"/sim_models/drone.glb",defaultZ:20,defaultY:5.5},
  {type:"tree",name:"树木",glb:"/sim_models/tree.glb",defaultZ:22,defaultY:0},
  {type:"building",name:"建筑",glb:"/sim_models/building.glb",defaultZ:48,defaultY:0},
  {type:"chart",name:"光学靶板",glb:"/sim_models/chart.glb",defaultZ:10,defaultY:0},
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
      {type:"drone",x:0.4,y:5.5,z:18,yaw:20,scale:1.0},
      {type:"drone",x:-3.5,y:9.5,z:36,yaw:-30,scale:1.0},
      {type:"person",x:-1.8,y:0,z:20,yaw:15,scale:1.0},
      {type:"armored",x:4.2,y:0,z:32,yaw:-25,scale:1.0},
      {type:"tree",x:8.5,y:0,z:28,yaw:10,scale:1.1},
    ]
  }
];

function createStage3DState(init={}){
  const preset=STAGE3D_PRESETS[0];
  let nextId=1;
  return {
    open:Boolean(init.open),
    mode:"director", // "director" | "camera"
    whitebox:false,
    illumination:init.illumination||"daylight",
    fovDeg:init.fovDeg||14,
    camHeight:preset.camHeight,
    camPitch:preset.camPitch,
    camYaw:preset.camYaw,
    ground:preset.ground,
    selectedId:null,
    nextId:preset.items.length+1,
    customTemplates:{}, // key -> THREE.Object3D template for imported GLB/OBJ
    items:preset.items.map(it=>({id:nextId++,...it})),
  };
}

// Module-level cache for bundled GLB prototypes so cloning is instant.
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
        if(obj.isMesh){
          obj.castShadow=true;
          obj.receiveShadow=true;
        }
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
      obj.castShadow=true;
      obj.receiveShadow=true;
      if(!obj.material){
        obj.material=new THREE.MeshStandardMaterial({color:0xd8e2ec,roughness:0.7,metalness:0.05});
      }
    }
  });
  holder.add(root);
  return holder;
}

function _stageEnvPalette(illum,ground){
  const night=["urban_night","full_moon","quarter_moon","starlight","overcast_starlight"].includes(illum);
  const twilight=illum==="twilight";
  const overcast=illum==="overcast";
  let sky=0x9ec5e8,fog=0xc8ddf0,sunColor=0xfff8eb,sunInt=1.45,ambInt=0.58,gnd=0x6f8068;
  if(overcast){sky=0xbcc6cf;fog=0xc9d2da;sunColor=0xf1f5f9;sunInt=0.9;ambInt=0.78;gnd=0x6c776b;}
  else if(twilight){sky=0x443b57;fog=0x6e595a;sunColor=0xffb380;sunInt=0.85;ambInt=0.38;gnd=0x423e3a;}
  else if(night){sky=0x0b1324;fog=0x131d31;sunColor=0x8cb8ff;sunInt=0.45;ambInt=0.22;gnd=0x151e28;}
  if(ground==="sea")gnd=night?0x0e1f34:twilight?0x273b54:0x366994;
  else if(ground==="road")gnd=night?0x1b2028:twilight?0x3e3d3d:0x687076;
  else if(ground==="forest")gnd=night?0x121d16:twilight?0x2e392b:0x52694a;
  return {night,sky,fog,sunColor,sunInt,ambInt,gnd};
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
  presetSel.title="一键切换 3D 白模场景预设";
  presetSel.add(new Option("场景预设…",""));
  for(const pr of STAGE3D_PRESETS)presetSel.add(new Option(pr.name,pr.id));

  const addSel=document.createElement("select");
  addSel.title="向 3D 空间添加内置 GLB 白模";
  addSel.add(new Option("＋ 添加白模…",""));
  for(const c of STAGE3D_CATALOG)addSel.add(new Option(`＋ ${c.name}`,c.type));

  // Import local .glb / .gltf / .obj
  const importInput=document.createElement("input");
  importInput.type="file";
  importInput.accept=".glb,.gltf,.obj";
  importInput.hidden=true;
  const importBtn=document.createElement("button");
  importBtn.type="button";
  importBtn.textContent="导入 GLB / OBJ";
  importBtn.title="从本地导入任意 .glb / .gltf / .obj 3D 模型放入场景";
  importBtn.onclick=()=>importInput.click();

  const modeBtn=document.createElement("button");
  modeBtn.type="button";
  const updateModeBtn=()=>{modeBtn.textContent=state.mode==="director"?"切到镜头机位":"切回 3D 导演视角";};

  const clayBtn=document.createElement("button");
  clayBtn.type="button";
  const updateClayBtn=()=>{clayBtn.textContent=state.whitebox?"材质：纯白模":"材质：原始材质";};

  const illumSel=document.createElement("select");
  for(const [k,v] of [["daylight","日光"],["overcast","阴天"],["twilight","黄昏"],["urban_night","城市夜景"],["full_moon","满月夜"],["starlight","星光夜"]]){
    illumSel.add(new Option("照明："+v,k));
  }
  illumSel.value=state.illumination;

  const renderBtn=document.createElement("button");
  renderBtn.type="button";
  renderBtn.className="primary";
  renderBtn.textContent="送入像面模拟";
  renderBtn.title="从当前镜头机位捕获 512×512 真实透视画面并送入 Optiland 光学追迹";

  const exportPngBtn=document.createElement("button");
  exportPngBtn.type="button";
  exportPngBtn.textContent="导出当前帧 PNG";
  exportPngBtn.title="导出当前镜头机位 512×512 PNG";
  exportPngBtn.onclick=()=>{
    renderer.setSize(512,512,false);
    optCam.aspect=1.0;optCam.updateProjectionMatrix();
    renderOnce({forceCamera:true,clean:true,square:true});
    const url=renderer.domElement.toDataURL("image/png");
    renderer.setSize(W,H,false);
    renderOnce();
    const a=document.createElement("a");a.href=url;a.download="stage_3d_frame.png";a.click();
  };
  bar.append(presetSel,addSel,importBtn,importInput,modeBtn,clayBtn,illumSel,exportPngBtn,renderBtn);

  // --- Viewport ---
  const viewport=document.createElement("div");
  viewport.className="stage3dViewport";
  const W=800,H=420;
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

  const props=document.createElement("div");
  props.className="stage3dProps";

  wrap.append(bar,viewport,props);
  container.append(wrap);

  // --- Three.js Scene ---
  const scene=new THREE.Scene();
  const directorCam=new THREE.PerspectiveCamera(48,W/H,0.2,600);
  directorCam.position.set(-14,11,-10);

  const optCam=new THREE.PerspectiveCamera(Math.max(8,Math.min(130,(state.fovDeg||14)*2)),1.0,0.3,450);
  const camHelper=new THREE.CameraHelper(optCam);
  scene.add(optCam,camHelper);

  // Optical camera body mesh (visible in director mode)
  const camRigMesh=new THREE.Mesh(
    new THREE.BoxGeometry(0.55,0.42,0.75),
    new THREE.MeshStandardMaterial({color:0x1e3a5f,roughness:0.4,metalness:0.5})
  );
  scene.add(camRigMesh);

  const controls=new OrbitControls(directorCam,renderer.domElement);
  controls.enableDamping=true;
  controls.dampingFactor=0.08;
  controls.target.set(0,1.2,20);
  controls.maxPolarAngle=Math.PI/2-0.02;
  controls.minDistance=3;
  controls.maxDistance=220;

  // Lights
  const hemiLight=new THREE.HemisphereLight(0xdbeafe,0x475569,0.65);
  scene.add(hemiLight);
  const sunLight=new THREE.DirectionalLight(0xfff8eb,1.45);
  sunLight.position.set(-28,46,-20);
  sunLight.castShadow=true;
  sunLight.shadow.mapSize.set(1024,1024);
  sunLight.shadow.camera.near=5;
  sunLight.shadow.camera.far=200;
  sunLight.shadow.camera.left=-60;
  sunLight.shadow.camera.right=60;
  sunLight.shadow.camera.top=60;
  sunLight.shadow.camera.bottom=-60;
  sunLight.shadow.bias=-0.0005;
  scene.add(sunLight);

  // Ground plane + road strip + meter grid + night stars
  const groundMat=new THREE.MeshStandardMaterial({color:0x52694a,roughness:0.92,metalness:0.0});
  const groundMesh=new THREE.Mesh(new THREE.PlaneGeometry(500,500),groundMat);
  groundMesh.rotation.x=-Math.PI/2;
  groundMesh.position.set(0,0,120);
  groundMesh.receiveShadow=true;
  scene.add(groundMesh);

  const roadMesh=new THREE.Mesh(
    new THREE.PlaneGeometry(8.5,260),
    new THREE.MeshStandardMaterial({color:0x475569,roughness:0.88})
  );
  roadMesh.rotation.x=-Math.PI/2;
  roadMesh.position.set(0,0.015,120);
  roadMesh.receiveShadow=true;
  scene.add(roadMesh);

  const gridHelper=new THREE.GridHelper(160,32,0x3b82f6,0x94a3b8);
  gridHelper.position.set(0,0.02,70);
  gridHelper.material.opacity=0.28;
  gridHelper.material.transparent=true;
  scene.add(gridHelper);

  // Night starfield
  const starGeo=new THREE.BufferGeometry();
  const starPos=[];
  for(let i=0;i<180;i++){
    const a=(i*137.5)*Math.PI/180;
    const elev=0.12+((i*31)%100)/100*0.75;
    const r=280;
    starPos.push(Math.cos(a)*Math.cos(elev)*r,Math.sin(elev)*r,Math.sin(a)*Math.cos(elev)*r);
  }
  starGeo.setAttribute("position",new THREE.Float32BufferAttribute(starPos,3));
  const starPoints=new THREE.Points(starGeo,new THREE.PointsMaterial({color:0xe0f2fe,size:1.6,sizeAttenuation:false}));
  scene.add(starPoints);

  // Selection ring on ground
  const selRing=new THREE.Mesh(
    new THREE.RingGeometry(0.9,1.12,28),
    new THREE.MeshBasicMaterial({color:0xf59e0b,side:THREE.DoubleSide})
  );
  selRing.rotation.x=-Math.PI/2;
  selRing.position.y=0.04;
  selRing.visible=false;
  scene.add(selRing);

  const clayMat=new THREE.MeshStandardMaterial({color:0xe2e8f0,roughness:0.78,metalness:0.04});
  const objectsGroup=new THREE.Group();
  scene.add(objectsGroup);
  const meshMap=new Map(); // item.id -> THREE.Object3D

  function applyWhiteboxToObj(root,whitebox){
    root.traverse(o=>{
      if(!o.isMesh)return;
      if(!o.userData._origMat)o.userData._origMat=o.material;
      o.material=whitebox?clayMat:o.userData._origMat;
    });
  }

  function syncOptCamera(){
    optCam.fov=Math.max(8,Math.min(130,(state.fovDeg||14)*2));
    optCam.position.set(0,state.camHeight,0);
    const yaw=state.camYaw*Math.PI/180;
    const pitch=state.camPitch*Math.PI/180;
    const look=new THREE.Vector3(
      Math.sin(yaw)*Math.cos(pitch)*20,
      state.camHeight+Math.sin(pitch)*20,
      Math.cos(yaw)*Math.cos(pitch)*20
    );
    optCam.lookAt(look);
    optCam.updateProjectionMatrix();
    optCam.updateMatrixWorld();
    camHelper.update();
    camRigMesh.position.copy(optCam.position);
    camRigMesh.lookAt(look);
  }

  function syncEnvironment(){
    const pal=_stageEnvPalette(state.illumination,state.ground);
    scene.background=new THREE.Color(pal.sky);
    scene.fog=new THREE.FogExp2(pal.fog,pal.night?0.0045:0.0022);
    groundMat.color.setHex(pal.gnd);
    roadMesh.visible=state.ground==="road";
    sunLight.color.setHex(pal.sunColor);
    sunLight.intensity=pal.sunInt;
    hemiLight.intensity=pal.ambInt;
    starPoints.visible=pal.night;
  }

  function syncItemTransform(item,obj){
    obj.position.set(item.x,item.y,item.z);
    obj.rotation.set(0,(item.yaw||0)*Math.PI/180,0);
    const s=item.scale||1;
    obj.scale.set(s,s,s);
    if(item.id===state.selectedId){
      selRing.visible=true;
      selRing.position.set(item.x,0.04,item.z);
      const r=Math.max(0.7,s*(item.type==="ship"?6:item.type==="building"?4.5:item.type==="armored"?3:item.type==="car"?2.2:1.0));
      selRing.scale.set(r,r,1);
    }
  }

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
    applyWhiteboxToObj(clone,state.whitebox);
    syncItemTransform(item,clone);
    objectsGroup.add(clone);
    meshMap.set(item.id,clone);
    renderOnce();
  }

  function rebuildAllMeshes(){
    for(const obj of meshMap.values())objectsGroup.remove(obj);
    meshMap.clear();
    selRing.visible=false;
    for(const item of state.items)spawnItemMesh(item);
  }

  function renderOnce(opts={}){
    const isCam=opts.forceCamera||state.mode==="camera";
    const clean=Boolean(opts.clean);
    syncEnvironment();
    syncOptCamera();
    gridHelper.visible=!clean&&!isCam;
    camHelper.visible=!clean&&!isCam;
    camRigMesh.visible=!clean&&!isCam;
    selRing.visible=!clean&&!isCam&&state.selectedId!=null&&meshMap.has(state.selectedId);
    if(selRing.visible){
      const sel=state.items.find(x=>x.id===state.selectedId);
      if(sel)syncItemTransform(sel,meshMap.get(sel.id));
    }
    const activeCam=isCam?optCam:directorCam;
    if(isCam&&!opts.square){
      optCam.aspect=W/H;
      optCam.updateProjectionMatrix();
    }
    renderer.render(scene,activeCam);
    if(!clean){
      hud.textContent=isCam
        ?`镜头机位视角 · 半视场 ${(state.fovDeg||14).toFixed(1)}°（真实 WebGL 3D 白模）`
        :"3D 导演视角（左键拖空白旋转 / 点击并拖拽白模移动 / 滚轮缩放）";
    }
  }

  // --- Raycast select & ground-plane drag ---
  const raycaster=new THREE.Raycaster();
  const groundPlane=new THREE.Plane(new THREE.Vector3(0,1,0),0);
  const pointer=new THREE.Vector2();
  let dragItem=null;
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
        state.selectedId=id;
        dragItem=item;
        controls.enabled=false;
        const hitPt=new THREE.Vector3();
        if(raycaster.ray.intersectPlane(groundPlane,hitPt)){
          dragOffset.set(item.x-hitPt.x,0,item.z-hitPt.z);
        }
        syncInspector();
        renderOnce();
      }
    }
  });

  renderer.domElement.addEventListener("pointermove",ev=>{
    if(!dragItem)return;
    setPointer(ev);
    raycaster.setFromCamera(pointer,directorCam);
    const hitPt=new THREE.Vector3();
    if(raycaster.ray.intersectPlane(groundPlane,hitPt)){
      dragItem.x=Number((hitPt.x+dragOffset.x).toFixed(1));
      dragItem.z=Number(Math.max(1.0,hitPt.z+dragOffset.z).toFixed(1));
      const obj=meshMap.get(dragItem.id);
      if(obj)syncItemTransform(dragItem,obj);
      syncInspector();
      renderOnce();
    }
  });

  window.addEventListener("pointerup",()=>{
    if(dragItem){dragItem=null;controls.enabled=true;}
  });

  controls.addEventListener("change",()=>{if(state.mode==="director")renderOnce();});

  // --- Inspector ---
  function mkNum(label,val,step,onChange){
    const l=document.createElement("label");
    l.textContent=label;
    const inp=document.createElement("input");
    inp.type="number";inp.step=String(step);inp.value=String(val);
    inp.oninput=()=>{const v=inp.valueAsNumber;if(Number.isFinite(v)){onChange(v);renderOnce();}};
    l.append(inp);
    return l;
  }

  function syncInspector(){
    props.replaceChildren();
    const sel=state.items.find(it=>it.id===state.selectedId);
    if(sel){
      const cat=STAGE3D_CATALOG.find(c=>c.type===sel.type);
      const tag=document.createElement("strong");
      tag.textContent=`已选：${sel.label||cat?.name||sel.type}`;
      props.append(
        tag,
        mkNum("物距 Z(m)",sel.z,0.5,v=>{sel.z=Math.max(0.5,v);const o=meshMap.get(sel.id);if(o)syncItemTransform(sel,o);}),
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
        syncInspector();renderOnce();
      };
      props.append(del);
    }else{
      const hint=document.createElement("span");
      hint.textContent="点击 3D 白模选中并拖拽调整位置；";
      props.append(hint);
    }
    props.append(
      mkNum("机位高(m)",state.camHeight,0.2,v=>{state.camHeight=Math.max(0.3,v);}),
      mkNum("俯仰 °",Number(state.camPitch.toFixed(1)),1,v=>{state.camPitch=Math.max(-45,Math.min(45,v));}),
      mkNum("偏航 °",Number(state.camYaw.toFixed(1)),1,v=>{state.camYaw=Math.max(-90,Math.min(90,v));}),
    );
  }

  // --- Toolbar events ---
  presetSel.onchange=()=>{
    const pr=STAGE3D_PRESETS.find(x=>x.id===presetSel.value);
    if(!pr)return;
    let nid=1;
    state.camHeight=pr.camHeight;state.camPitch=pr.camPitch;state.camYaw=pr.camYaw;state.ground=pr.ground;
    state.items=pr.items.map(it=>({id:nid++,...it}));
    state.nextId=nid;state.selectedId=state.items[0]?.id??null;
    presetSel.value="";
    rebuildAllMeshes();syncInspector();renderOnce();
  };

  addSel.onchange=()=>{
    const c=STAGE3D_CATALOG.find(x=>x.type===addSel.value);
    if(!c)return;
    const item={id:state.nextId++,type:c.type,x:Number(((Math.random()-0.5)*4).toFixed(1)),y:c.defaultY,z:c.defaultZ,yaw:0,scale:1.0};
    state.items.push(item);state.selectedId=item.id;
    addSel.value="";
    spawnItemMesh(item);syncInspector();
  };

  importInput.onchange=()=>{
    const file=importInput.files?.[0];
    if(!file)return;
    const ext=file.name.split(".").pop().toLowerCase();
    const key="custom_"+Date.now();
    const label=file.name.replace(/\.[^.]+$/,"").slice(0,18);
    const finish=root=>{
      const norm=_normalizeImportedObject(THREE,root,2.0);
      state.customTemplates[key]=norm;
      const item={id:state.nextId++,type:"custom",customKey:key,label,x:0,y:0,z:18,yaw:0,scale:1.0};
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

  clayBtn.onclick=()=>{
    state.whitebox=!state.whitebox;
    for(const obj of meshMap.values())applyWhiteboxToObj(obj,state.whitebox);
    updateClayBtn();renderOnce();
  };
  updateClayBtn();

  illumSel.onchange=()=>{state.illumination=illumSel.value;renderOnce();};

  renderBtn.onclick=()=>{
    // Capture clean square 512x512 optical camera view
    renderer.setSize(512,512,false);
    optCam.aspect=1.0;
    optCam.updateProjectionMatrix();
    renderOnce({forceCamera:true,clean:true,square:true});
    const pngB64=renderer.domElement.toDataURL("image/png");
    renderer.setSize(W,H,false);
    renderOnce();

    const sel=state.items.find(it=>it.id===state.selectedId);
    const focusZ=sel?Math.max(0.5,sel.z):(state.items.length?Math.max(0.5,Math.min(...state.items.map(i=>Math.max(0.5,i.z)))):20);
    if(typeof options.onRenderToOptics==="function"){
      options.onRenderToOptics({pngB64,objectDistanceM:Number(focusZ.toFixed(2)),illumination:state.illumination});
    }
  };

  rebuildAllMeshes();
  syncInspector();
  renderOnce();
  return {redraw:renderOnce};
}

if(typeof module!=="undefined"&&module.exports){
  module.exports={STAGE3D_CATALOG,STAGE3D_PRESETS,createStage3DState};
}
