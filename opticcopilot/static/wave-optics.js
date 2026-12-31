"use strict";

const waveViews=new Set(["interferogram","foucault","contrast_loss"]);
const waveInputs={
  fringe_scale:["interferogram","条纹倍率",1],
  tilt_x:["interferogram","X 条纹数",0],tilt_y:["interferogram","Y 条纹数",0],
  phase_waves:["interferogram","相移 λ",0],
  sx:["interferogram","子孔径 Sx",0],sy:["interferogram","子孔径 Sy",0],sr:["interferogram","半径 Sr",1],
  include_opl:["interferogram","计入主光线光程差",false],
  vertex_reference:["interferogram","像面顶点参考",false],
  exit_projection:["interferogram","出瞳投影",false],
  block_side:["foucault","遮挡侧",{left:"左 −X",right:"右 +X",above:"上 +Y",below:"下 −Y"}],
  knife_um:["foucault","刀口位置 μm",0],
  shift_x:["foucault","偏心 X / 图宽",0],shift_y:["foucault","偏心 Y / 图高",0],
  scale_x:["foucault","缩放 X",1],scale_y:["foucault","缩放 Y",1],
  direction:["contrast_loss","剪切方向",{tangential:"子午 Y",sagittal:"弧矢 X"}],
};
function waveParameterKeys(view){
  return Object.keys(waveInputs).filter(k=>waveInputs[k][0]===view);
}
const pupilDefaults=Object.fromEntries(["sx","sy","sr","include_opl","vertex_reference","exit_projection"]
  .map(key=>[key,waveInputs[key][2]]));

function beamOptions(input,configs,selected){
  input.replaceChildren();
  input.add(new Option("理想球面波",""));
  input.add(new Option("基准","基准"));
  for(const cfg of configs)input.add(new Option(cfg.name.trim(),cfg.name.trim()));
  input.value=selected??"";
  if(input.selectedIndex<0)input.add(new Option("原结构已移除 · "+selected,selected,false,true));
}

function shadowPicker(target,initial,primary=false){
  const payload=document.createElement("input"),title=document.createElement("output");
  payload.type="hidden";
  if(primary){payload.id="shadowPayload";title.id="shadowName";}
  function write(data){
    payload.value=data?JSON.stringify(data):"";
    title.textContent=data?data.name+" · "+data.width+" × "+data.height:"未载入实测图";
  }
  function changed(data){
    write(data);
    payload.dispatchEvent(new Event("input",{bubbles:true}));
  }
  const load=control("实测阴影…",()=>{
    const project=currentProjectTabId;
    const file=document.createElement("input");
    file.type="file";file.accept="image/png,image/bmp";
    file.onchange=()=>guard(async()=>{
      const src=file.files[0];
      if(!src)return;
      const bitmap=await createImageBitmap(src,{colorSpaceConversion:"none"});
      const {width,height}=bitmap;
      try{
        if(Math.min(width,height)<2||Math.max(width,height)>512)throw Error("请使用每边 2 至 512 像素的 8 位灰度 PNG 或 BMP。");
        const canvas=document.createElement("canvas");
        canvas.width=width;canvas.height=height;
        const ctx=canvas.getContext("2d");
        ctx.drawImage(bitmap,0,0);
        const pixels=ctx.getImageData(0,0,width,height).data;
        let bytes="";
        for(let i=0;i<pixels.length;i+=4){
          if(pixels[i+3]!==255||pixels[i]!==pixels[i+1]||pixels[i]!==pixels[i+2])
            throw Error("实测图须为不透明灰度图，黑色为 0，白色为 1。");
          bytes+=String.fromCharCode(pixels[i]);
        }
        if(project===currentProjectTabId&&target.isConnected)
          changed({name:src.name,width,height,gray_u8:btoa(bytes)});
      }finally{bitmap.close();}
    });
    file.click();
  });
  payload.setImage=write;
  write(initial);
  target.append(payload,load,title,control("移除实测图",()=>changed(null)));
  return payload;
}

function setupWaveOptics(){
  const anchor=$("cutLabel");
  for(const [key,[,label,value]] of Object.entries(waveInputs)){
    const node=document.createElement("label");
    node.id="waveLabel-"+key;node.hidden=true;
    const choice=typeof value==="object";
    const input=document.createElement(choice?"select":"input");
    input.id=key;
    if(choice)for(const [v,name] of Object.entries(value))input.add(new Option(name,v));
    else if(typeof value==="boolean")Object.assign(input,{type:"checkbox",checked:value});
    else Object.assign(input,{type:"number",value,step:"any",required:true});
    input.oninput=()=>analysisConditionChanged("波前分析条件已改变");
    node.append(label+" ",input);anchor.before(node);
  }
  for(const key of ["beam_a","beam_b"]){
    const node=document.createElement("label"),input=document.createElement("select");
    input.id=key;node.id="waveLabel-"+key;node.hidden=true;
    beamOptions(input,[],key==="beam_a"?"基准":null);
    input.onchange=()=>analysisConditionChanged("干涉臂已改变");
    node.append(key==="beam_a"?"测量臂 ":"参考臂 ",input);
    anchor.before(node);
  }
  const image=document.createElement("span");
  image.id="waveShadow";image.hidden=true;anchor.before(image);
  shadowPicker(image,null,true).oninput=()=>{
    if($("view").value==="foucault"){showWaveOptions("foucault");analysisConditionChanged("实测图已改变");}
  };
}

function showWaveOptions(view){
  const interference=view==="interferogram";
  $("waveShadow").hidden=view!=="foucault";
  for(const [key,[kind]] of Object.entries(waveInputs)){
    const registration=key.startsWith("shift_")||key.startsWith("scale_");
    $("waveLabel-"+key).hidden=view!==kind||(registration&&!$("shadowPayload").value);
  }
  $("waveLabel-beam_a").hidden=$("waveLabel-beam_b").hidden=!interference;
  if(!waveViews.has(view))return;
  $("tiltLabel").hidden=$("angle").hidden=false;
  if(interference){
    const configs=handLimits().configurations??[];
    for(const key of ["beam_a","beam_b"])beamOptions($(key),configs,$(key).value);
  }
}

function waveParameters(kind,field_deg){
  const args={kind,field_deg,grid:+$("grid").value,remove_tilt:$("removeTilt").checked};
  if(kind==="interferogram"){
    args.beam_a=$("beam_a").value||null;args.beam_b=$("beam_b").value||null;
    args.configurations=handLimits().configurations??[];
  }else if(kind==="foucault"){
    args.shadow_image=JSON.parse($("shadowPayload").value||"null");
  }else args.frequency=$("frequency").valueAsNumber;
  for(const key of waveParameterKeys(kind)){
    const field=$(key);
    if(field.parentElement.hidden){args[key]=waveInputs[key][2];continue;}
    if(!field.checkValidity())throw Error("请检查"+waveInputs[key][1]);
    args[key]=field.type==="checkbox"?field.checked:field.type==="number"?field.valueAsNumber:field.value;
  }
  return args;
}

const waveMapLabels={
  fringe:"归一化条纹强度",phase:"含载频相差 λ",difference:"两臂 OPD 差 λ",
  shadow:"阴影强度",measured:"配准实测强度",error:"计算 − 实测",opd:"追迹 OPD λ",
  loss:"局部 MTF 损失",in_phase:"沿 OTF 方向的贡献",limit:"零相位 MTF 贡献"
};
function drawWaveOptics(panel,d,args){
  const num=x=>Number.isFinite(x)?Number(x.toPrecision(7)):"—";
  const n=d.grid,keys=Object.keys(d.maps),pos=i=>2*i/(n-1)-1;
  const names={interferogram:"干涉图",foucault:"傅科刀口",contrast_loss:"对比度损失"};
  const title=names[d.kind]+" · "+d.wavelength_nm+" nm · "+opticalFieldLabel(d);
  const rows=[["参考基准",d.vertex_reference?"像面顶点 · 一阶倾斜":"主光线参考球"],
    ["去活塞和倾斜",d.remove_tilt?"是":"否"],["每轴采样",n]];
  const {sx=0,sy=0,sr=1,projection}=d;
  const px=i=>sx+sr*pos(i),py=i=>sy+sr*pos(i),local=sr!==1;
  const [axisX,axisY]=local?["Fx","Fy"]:["Px","Py"];
  const extra={};
  const beams=d.kind==="interferogram"?[d.beam_a??"理想球面波",d.beam_b??"理想球面波"]:["",""];
  if(d.kind==="interferogram"){
    rows.push(["测量臂 / 参考臂",beams.join(" / ")],
      ["子孔径 Sx / Sy / Sr",[sx,sy,sr].join(" / ")],
      ["倍率 / 相移 λ",d.fringe_scale+" / "+d.phase_waves],["X / Y 条纹数",d.tilt_x+" / "+d.tilt_y]);
    if(d.include_opl){
      extra["主光线 A − B mm"]=d.chief_opl_difference_mm;
      extra["光程相位偏置 λ（含倍率）"]=d.opl_offset_waves;
      rows.push(...Object.entries(extra));
    }
    if(projection){
      rows.push([projection.beam+" 工作 F/# · X / Y",num(projection.fno_x)+" / "+num(projection.fno_y)],
        ["标定弦半径 · X / Y",projection.radius_x+" / "+projection.radius_y]);
      extra["工作 F/# X"]=projection.fno_x;extra["工作 F/# Y"]=projection.fno_y;
    }
    panel.append(bar(title,"共同通光 "+d.common_points,"OPD 差 RMS "+num(d.difference_rms_waves)+" λ",
      "PV "+num(d.difference_pv_waves)+" λ"));
    analysisTable(["结构","入瞳直径 mm","通过 / 发射","OPD RMS λ","PV λ","最大相邻差 λ"],
      Object.entries(d.beams).map(([name,b])=>[name,num(b.epd_mm),b.arrived+" / "+b.launched,
        num(b.rms_waves),num(b.pv_waves),num(b.max_step_waves)]),panel);
    if(d.include_opl||d.vertex_reference){
      for(const [arm,name] of [["A",d.beam_a],["B",d.beam_b]]){
        const b=name==null?null:d.beams[name];
        extra[arm+" 主光线光程 mm"]=b?.chief_opl_mm??0;
        extra[arm+" 光程起点"]=b?.opl_reference??"ideal";
      }
      analysisTable(["结构","光程起点","主光线光程 mm","像面 X / Y mm","顶点倾斜 PV λ"],
        Object.entries(d.beams).map(([name,b])=>[name,b.opl_reference==="object_point"?"物点":"首面顶点入射波面",
          b.chief_opl_mm,b.chief_xy_mm.map(num).join(" / "),num(b.vertex_tilt_pv_waves)]),panel);
    }
  }else{
    rows.push(["入瞳直径 mm",num(d.epd_mm)],["通过 / 发射",d.arrived+" / "+d.launched],
      ["OPD RMS / PV λ",num(d.rms_waves)+" / "+num(d.pv_waves)],
      ["标定轴 / 归一化半径",d.axis+" / "+num(d.calibration_radius)],["频率间隔 lp/mm",num(d.step_lp_mm)]);
    if(d.kind==="foucault"){
      const side=waveInputs.block_side[2][d.block_side];
      panel.append(bar(title,"遮挡 "+side,"刀口 "+d.knife_um+" μm","透过 "+num(100*d.transmitted)+"%"));
      rows.push(["像面采样间距 μm",num(d.pitch_um)],["刀口法向 FFT 点数",d.fft_length],["阴影峰值",num(d.shadow_peak)]);
      const c=d.comparison;
      if(c){
        panel.append(bar(c.reference_name,c.width+" × "+c.height,"重合 "+c.overlap,"RMS 差 "+num(c.rms),"平均差 "+num(c.bias)));
        rows.push(["实测偏心 X / Y",c.shift_x+" / "+c.shift_y],["实测缩放 X / Y",c.scale_x+" / "+c.scale_y]);
      }
    }else{
      panel.append(bar(title,waveInputs.direction[2][d.direction],d.frequency_lp_mm+" lp/mm",
        "零相位 "+num(d.zero_phase_mtf),"MTF "+num(d.mtf),"损失 "+num(d.contrast_loss)));
      rows.push(["参与配对的瞳点",d.paired_points],["OTF 相位 rad",num(d.otf_phase_rad)]);
      analysisTable(["瞳移 / 点","频率 lp/mm","复自相关插值权重","有效光线对"],
        d.shears.map(s=>[s.shear,num(s.frequency_lp_mm),num(s.weight),s.pairs]),panel);
    }
  }
  const note=document.createElement("p");note.textContent=d.note;
  rows.push(["最大相邻相差 λ",num(d.max_step_waves)]);
  if(d.max_step_waves>0.5){
    note.className="error";
    note.textContent+=" 相邻相差超过半波，可能出现混叠，请提高每轴采样后复核。";
  }
  if(d.calibration_radius<1||projection?.radius_x<1||projection?.radius_y<1)
    note.textContent+=" 边缘截光，按轴上可用的最大对称弦估计尺度。";
  panel.append(note);
  const mode=document.createElement("select"),scale=document.createElement("select"),cut=document.createElement("select");
  mode.setAttribute("aria-label","波前数据层");scale.setAttribute("aria-label","强度显示");cut.setAttribute("aria-label","截面方向");
  keys.forEach(k=>mode.add(new Option(waveMapLabels[k],k)));
  scale.add(new Option("线性","linear"));scale.add(new Option("对数","log"));
  cut.add(new Option("水平截面","x"));cut.add(new Option("垂直截面","y"));
  const index=document.createElement("input");
  Object.assign(index,{type:"number",min:1,max:n,step:1,value:n/2,title:"行从下向上，列从左向右，从 1 计数"});
  const readout=document.createElement("output"),figure=document.createElement("figure"),caption=document.createElement("figcaption");
  const canvas=document.createElement("canvas"),section=document.createElement("div");
  canvas.className="fieldMap";canvas.width=760;canvas.height=600;
  const ctx=canvas.getContext("2d"),size=512;
  const width=size*(projection?.scale_x??1),height=size*(projection?.scale_y??1);
  const x0=73+(size-width)/2,y0=24+(size-height)/2;
  // 光程常数可达数十万波。图层和截面显示相对值，指针、导出仍读完整相差。
  const datum=()=>mode.value==="phase"?d.opl_offset_waves??0:0;
  const layerLabel=()=>waveMapLabels[mode.value]+(datum()?" · 已扣除光程偏置 "+datum()+" λ":"");
  const pixels=document.createElement("canvas");pixels.width=pixels.height=n;
  const raster=pixels.getContext("2d");
  function render(){
    const key=mode.value,values=d.maps[key],signed=["difference","opd","phase","error","in_phase"].includes(key);
    const offset=datum();
    scale.disabled=signed;
    if(signed)scale.value="linear";
    const logarithmic=!signed&&scale.value==="log";
    let peak=["fringe","shadow","measured"].includes(key)?1:0;
    for(const row of values)for(const v of row)if(v!=null)peak=Math.max(peak,Math.abs(v-offset));
    const transform=x=>logarithmic?Math.log1p(999*x)/Math.log(1000):x;
    function color(x){
      if(signed)return x<0?[246+217*x,248+152*x,250+90*x]:[246-50*x,248-197*x,250-215*x];
      const g=255*transform(x);
      return key==="loss"||key==="limit"?[253-69*g/255,248-206*g/255,221-203*g/255]:[g,g,g];
    }
    const image=raster.createImageData(n,n);
    for(let y=0;y<n;y++)for(let x=0;x<n;x++){
      const v=values[y][x];
      if(v!=null)image.data.set([...color(peak?(v-offset)/peak:0),255],4*((n-1-y)*n+x));
    }
    raster.putImageData(image,0,0);
    ctx.fillStyle="white";ctx.fillRect(0,0,760,600);
    ctx.fillStyle="#e2eaf2";ctx.fillRect(x0,y0,width,height);
    ctx.imageSmoothingEnabled=false;ctx.drawImage(pixels,x0,y0,width,height);
    ctx.strokeStyle="#8aa0b5";ctx.strokeRect(x0,y0,width,height);
    ctx.font="16px sans-serif";ctx.fillStyle="#243d53";
    for(let i=0;i<=4;i++){
      const t=(0.5+(n-1)*i/4)/n;
      ctx.textAlign="center";ctx.fillText(i/2-1,x0+width*t,y0+height+24);
      ctx.textAlign="right";ctx.fillText(1-i/2,x0-9,y0+height*t+5);
    }
    ctx.fillText(axisY,x0-45,y0+height/2+5);ctx.fillText(axisX,x0+width/2+8,y0+height+51);
    for(let i=0;i<size;i++){
      const t=1-i/(size-1);
      const value=signed?2*t-1:logarithmic?(1000**t-1)/999:t;
      ctx.fillStyle="rgb("+color(value).map(Math.round).join(",")+")";ctx.fillRect(610,24+i,18,1);
    }
    ctx.textAlign="left";ctx.fillStyle="#243d53";
    for(let i=0;i<=4;i++){
      const t=1-i/4,label=peak*(signed?2*t-1:logarithmic?(1000**t-1)/999:t);
      ctx.fillText(Number(label.toPrecision(5)),635,29+size*i/4);
    }
    caption.textContent=title+" · "+layerLabel()+(projection?" · 出瞳投影":"")+(logarithmic?" · 对数":" · 线性")+" · 灰蓝留空";
    readout.textContent="移入读数，单击选取截面。";
    drawSection();
  }
  function drawSection(){
    section.replaceChildren();
    if(!index.value||!index.checkValidity()){section.textContent="截面范围 1 至 "+n;return;}
    const horizontal=cut.value==="x",i=index.valueAsNumber-1,grid=d.maps[mode.value];
    const values=horizontal?grid[i]:grid.map(row=>row[i]),offset=datum();
    const axes=horizontal?axisX+" · "+axisY:axisY+" · "+axisX;
    chart(layerLabel()+" / "+axes+" = "+num(pos(i)),Array.from({length:n},(_,j)=>pos(j)),
      [{name:waveMapLabels[mode.value],y:values.map(v=>v==null?null:v-offset)}],section);
  }
  canvas.onpointermove=canvas.onclick=e=>{
    const box=canvas.getBoundingClientRect();
    const x=Math.floor(((e.clientX-box.left)*canvas.width/box.width-x0)*n/width);
    const y=n-1-Math.floor(((e.clientY-box.top)*canvas.height/box.height-y0)*n/height);
    if(x<0||y<0||x>=n||y>=n){readout.textContent="移入读数，单击选取截面。";return;}
    readout.textContent=(local?"Fx "+num(pos(x))+" · Fy "+num(pos(y))+" · ":"")+
      "Px "+num(px(x))+" · Py "+num(py(y))+" · "+keys.map(k=>{
        const v=d.maps[k][y][x];
        return waveMapLabels[k]+" "+(k==="phase"&&d.include_opl?v??"—":num(v));
      }).join(" · ");
    if(e.type==="click"){index.value=(cut.value==="x"?y:x)+1;drawSection();}
  };
  const settings=Object.keys(waveInputs).filter(k=>d[k]!=null||d.comparison?.[k]!=null);
  const meta=[d.kind,d.grid,d.wavelength_nm,d.field_number,d.field_x,d.field_deg,d.field_unit??"°",d.remove_tilt,d.reference,...beams,
    d.frequency_lp_mm,d.calibration_radius,d.comparison?.reference_name,...settings.map(k=>d[k]??d.comparison[k]),
    ...Object.values(extra)];
  function* csv(){
    for(let y=0;y<n;y++)for(let x=0;x<n;x++)
      yield [...meta,...(local?[pos(x),pos(y)]:[]),px(x),py(y),...keys.map(k=>d.maps[k][y][x])];
  }
  const exportData=control("全部图层 CSV",()=>saveTableCsv(title,[
    "分析","每轴点数","波长 nm","场号","视场 X","视场 Y","视场单位","去活塞和倾斜","参考基准","测量臂","参考臂","频率 lp/mm","标定弦半径","实测图",
    ...settings.map(k=>waveInputs[k][1]),...Object.keys(extra),...(local?["Fx","Fy"]:[]),"Px","Py",
    ...keys.map(k=>waveMapLabels[k])],csv()));
  mode.onchange=scale.onchange=render;
  cut.onchange=index.oninput=drawSection;
  figure.append(caption,canvas,readout);
  const actions=bar(mode,scale,exportData);
  if(args&&d.kind==="contrast_loss"&&d.frequency_lp_mm>0){
    const metric=d.direction==="sagittal"?"MECS":"MECT";
    actions.append(addWaveCriterion(d,args,metric),addWaveCriterion(d,args,"MECA"));
  }
  if(args?.shadow_image&&d.comparison)actions.append(addWaveCriterion(d,args,"FOUC"));
  panel.append(actions,figure,bar(cut,"行 / 列",index),section);
  analysisTable(["计算条件","值"],rows,panel);
  render();
}

// 从展示记录带入计算条件，更新分析面板中的控件不会改动已追加的行。
function addWaveCriterion(data,args,metric){
  return control("加入评价 · "+metric,()=>guard(()=>{
    const knife=metric==="FOUC";
    const settings={grid:data.grid,remove_tilt:data.remove_tilt};
    if(knife){
      settings.shadow_image=args.shadow_image;
      for(const key of waveParameterKeys("foucault"))settings[key]=args[key];
    }
    openPlan("optimize","merit",null,false,{
      metric,configuration:"基准",wavelength_nm:data.wavelength_nm,
      ...(data.field_number!=null?{field_number:data.field_number}:{field_deg:data.field_deg}),
      frequency_lp_mm:knife?null:data.frequency_lp_mm,wave_settings:settings,
      relation:"=",target:knife?0:1,scale:1,weight:1
    });
  }));
}

function waveOperand(cell,op){
  const settings=op.wave_settings??{},box=document.createElement("div"),knife=document.createElement("div");
  box.className="operandFormula waveOperand";
  const clone=(parent,key,title,value)=>{
    const label=document.createElement("label"),input=$(key).cloneNode(true);
    input.removeAttribute("id");input.hidden=false;
    if(input.type==="checkbox")input.checked=value;
    else input.value=value;
    label.append(title+" ",input);parent.append(label);
    return input;
  };
  const grid=clone(box,"grid","每轴点数",settings.grid??128);
  const tilt=clone(box,"removeTilt","去活塞和倾斜",settings.remove_tilt??false);
  const fields={};
  for(const key of waveParameterKeys("foucault")){
    const [,title,value]=waveInputs[key];
    fields[key]=clone(knife,key,title,settings[key]??(key==="block_side"?"left":value));
  }
  const image=document.createElement("div");
  const payload=shadowPicker(image,settings.shadow_image);
  knife.append(image);box.append(knife);cell.append(box);
  return {
    show(active,foucault){
      box.hidden=!active;knife.hidden=!foucault;
      grid.disabled=tilt.disabled=!active;
      for(const input of Object.values(fields))input.disabled=!foucault;
    },
    read(){
      if(box.hidden)return {};
      const wave_settings={grid:+grid.value,remove_tilt:tilt.checked};
      if(!knife.hidden){
        for(const [key,input] of Object.entries(fields))
          wave_settings[key]=input.type==="number"?input.valueAsNumber:input.value;
        wave_settings.shadow_image=JSON.parse(payload.value||"null");
      }
      return {wave_settings};
    }
  };
}
