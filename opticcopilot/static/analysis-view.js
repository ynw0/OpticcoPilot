"use strict";

// Read the displayed calculation, never the editable prescription or a new trace.
function resultHighlights(view,data,field){
  const panel=document.createElement("div");
  panel.className="resultHighlights";
  const show=n=>String(Number(n.toPrecision(5)));
  function item(title,value,condition){
    const block=document.createElement("div");
    block.append(reportElement("span",title),reportElement("strong",value),reportElement("small",condition));
    panel.append(block);
  }
  function statistic(label,unit,rows,value,condition,min=false){
    const valid=rows.filter(r=>!r.error&&Number.isFinite(value(r)));
    if(!valid.length){item(label,"—","没有有效采样");return;}
    const best=valid.reduce((a,b)=>(min?value(b)<value(a):value(b)>value(a))?b:a);
    const missing=rows.length-valid.length;
    item(label,show(value(best))+" "+unit,condition(best)+(missing?" · 缺 "+missing+" 项":""));
  }
  const fieldName=f=>f.field_deg+"°";
  const current=[data.wavelength_nm!=null?data.wavelength_nm+" nm":"",data.field_deg!=null?fieldName(data):""].filter(Boolean).join(" · ");
  if(["quality","standard_spot","spot_matrix"].includes(view)){
    const rows=view==="spot_matrix"?data.lines.flatMap(l=>l.fields.map(f=>({...f,source:l}))):data.fields;
    const condition=f=>[fieldName(f),f.source?f.source.wavelength_nm+" nm":data.wavelength_nm!=null?data.wavelength_nm+" nm":"",
      f.source?.configuration,f.source?.dz_mm!=null?"Δz "+f.source.dz_mm+" mm":""].filter(Boolean).join(" · ");
    statistic(view==="spot_matrix"?"最大质心 RMS":"最大 RMS 半径","μm",rows,f=>f.rms_um,condition);
    if(view==="quality"){
      if(rows.every(f=>f.mtf)){
        const mtfs=rows.flatMap(f=>["T","S"].map(key=>({f,key,...f.mtf[key]})));
        statistic("最低 FFT MTF","",mtfs,m=>m.value,m=>fieldName(m.f)+" · "+m.key+" · "+m.at_lp_mm+" lp/mm",true);
      }else{
        item("同轴 FFT MTF","—","含偏心、倾斜或坐标断点");
      }
    }else if(view==="standard_spot")statistic("最大 GEO 半径","μm",rows,f=>f.geo_um,condition);
    else statistic("最大参考 RMS","μm",rows,f=>f.reference_rms_um,condition);
    statistic("最低通光比例","%",rows,f=>f.launched&&Number.isFinite(f.arrived)?100*f.arrived/f.launched:null,
      f=>condition(f)+" · "+f.arrived+"/"+f.launched,true);
  }else if(view==="through_focus"){
    const focus=f=>"Δz "+show(f.dz_mm)+" mm · "+fieldName(data);
    statistic("采样最小 RMS","μm",data.samples,f=>f.rms_um,focus,true);
    for(const key of ["T","S"])statistic("采样最高 MTF · "+key,"",data.samples,f=>f[key],focus);
  }else if(view==="full_field"){
    item("有效场点",data.valid+" / "+data.requested,data.complete?"域内全部完成":"仅统计成功格点");
    if(data.valid){
      for(const [key,label] of [["astigmatism","最大初级像散"],["coma","最大初级彗差"]]){
        const p=data.peaks.absolute[key];
        item(label,show(p.waves)+" λ","X "+show(p.x)+"　Y "+show(p.y)+" "+data.unit);
      }
      const r=data.max_residual;
      item("最大拟合残差 RMS",show(r.residual_waves)+" λ","X "+show(r.x)+"　Y "+show(r.y)+" "+data.unit);
    }
  }else if(view==="opd"||view==="zernike"){
    const rows=data.fields??[data];
    statistic("波前 RMS"+(rows.length>1?" 最大值":""),"λ",rows,r=>r.rms_waves,fieldName);
    if(view==="opd")statistic("峰谷值","λ",rows,r=>r.pv_waves,()=>current);
    else statistic("拟合残差 RMS"+(rows.length>1?" 最大值":""),"λ",rows,r=>r.residual_waves,fieldName);
  }else if(view==="psf"){
    item("Strehl 比",Number.isFinite(data.strehl)?show(data.strehl):"—",current);
    item("像素尺寸",data.pixel_um.map(show).join(" × ")+" μm",data.shape.join(" × ")+" 像素");
  }else if(view==="energy"){
    const rows=data.fields.filter(f=>f.field_deg===field);
    statistic("80% 能量半径","μm",rows,f=>f.ee80_um,fieldName);
    statistic("最大几何半径","μm",rows,f=>f.geo_um,fieldName);
  }else if(view==="footprint"){
    const surface="第 "+data.surface+" 面 · ";
    statistic("最小径向余量","mm",data.fields,f=>f.margin_mm,f=>surface+fieldName(f),true);
    statistic("最大足迹半径","mm",data.fields,f=>f.radius_mm,f=>surface+fieldName(f));
    statistic("最低通过比例","%",data.fields,f=>f.launched?100*f.passed/f.launched:null,
      f=>fieldName(f)+" · "+f.passed+"/"+f.launched,true);
  }else if(view==="ray"){
    const last=data.path.at(-1),surface=r=>r.surface==="image"?"像面":"第 "+r.surface+" 面";
    item("光线状态",data.arrived?"到达像面":surface(last)+"中止",current);
    item("累计光程",Number.isFinite(last.opl_mm)?show(last.opl_mm)+" mm":"—",surface(last));
    statistic("最大入射角","°",data.path,r=>r.incidence_deg,surface);
  }else if(view==="field"){
    const c=data.curvature;
    const rows=c.field_deg.map((field_deg,i)=>({field_deg,i}));
    const magnitude=n=>Number.isFinite(n)?Math.abs(n):null;
    for(const [key,label] of [["tangential_mm","子午"],["sagittal_mm","弧矢"]])
      statistic(label+"最大焦移绝对值","mm",rows,r=>magnitude(c[key][r.i]),fieldName);
    statistic("最大畸变绝对值","%",data.distortion,r=>magnitude(r.percent),r=>fieldName(r)+" · "+data.projection);
  }else if(view==="fans"||view==="longitudinal"){
    const series=view==="fans"?[["tangential_um","子午 ΔY","μm"],["sagittal_um","弧矢 ΔX","μm"]]:[["longitudinal_mm","轴向偏移","mm"]];
    const axis=view==="fans"?data.pupil:data.zones;
    for(const [key,label,unit] of series){
      const rows=(view==="fans"?data.fans:[data]).flatMap(f=>f[key].map((v,i)=>({f,v,i})));
      statistic(label+" 最大绝对值",unit,rows,r=>Number.isFinite(r.v)?Math.abs(r.v):null,
        r=>(view==="fans"?fieldName(r.f):current)+" · 归一化瞳坐标 "+show(axis[r.i]));
    }
  }else if(view==="field_survey"){
    const rows=data.lines.flatMap(l=>data.field_deg.map((deg,i)=>({l,deg,i})));
    for(const [key,label,unit] of [["illumination_pct","最低相对照度","%"],["cra_deg","最大主光线角绝对值","°"],["lateral_um","最大横向色差绝对值","μm"]])
      statistic(label,unit,rows,r=>{const v=r.l[key][r.i];return key==="illumination_pct"?v:Number.isFinite(v)?Math.abs(v):null;},
        r=>r.deg+"° · "+r.l.wavelength_nm+" nm",key==="illumination_pct");
  }
  return panel;
}

// Keep curve samples off the exported pixels. The reader snaps to actual samples
// and explicitly marks gaps instead of interpolating missing rays.
const curveData=new WeakMap();
function registerCurve(canvas,x,series,left,right,x0,x1,axes="横坐标 → 纵坐标"){
  curveData.set(canvas,{x,series,left,right,x0,x1,axes});
}
function curveReading(node,fraction){
  const data=curveData.get(node);
  if(!data||fraction<data.left||fraction>data.right)return "";
  const at=data.x0+(fraction-data.left)/(data.right-data.left)*(data.x1-data.x0);
  const fmtPoint=n=>Number.isFinite(n)?Number(n.toPrecision(6)):"缺测";
  return data.series.map(line=>{
    const x=line.x??data.x;
    if(!x.length||at<Math.min(x[0],x.at(-1))||at>Math.max(x[0],x.at(-1)))return line.name+" · 缺测";
    let index=0;
    for(let j=1;j<x.length;j++)if(Math.abs(x[j]-at)<Math.abs(x[index]-at))index=j;
    return line.name+"　"+fmtPoint(x[index])+" → "+fmtPoint(line.y[index]);
  }).join("\n");
}
function mtfAxis(fs){
  const frequency=fs[0].mtf.T.at_lp_mm;
  return {frequency,max:Math.max(100,frequency*1.25)};
}
function registerMtf(canvas,fs){
  if(!fs[0]?.mtf){curveData.delete(canvas);return;}
  const {max}=mtfAxis(fs);
  registerCurve(canvas,[],fs.flatMap(f=>["T","S"].map(k=>({
    name:f.field_deg+"° "+k,x:f.mtf[k].frequency,y:f.mtf[k].modulation
  }))),52/560,526/560,0,max,"频率 lp/mm → MTF");
}
function setupGraphViewer(){
  const dialog=$("graphViewer"),stage=$("graphStage"),image=$("graphImage"),hint=$("graphHint");
  let plots=[],index=0,scale=1,ratio=1;
  function zoom(next){
    scale=Math.max(1,Math.min(next,8));
    const width=Math.min(stage.clientWidth-16,(stage.clientHeight-16)*ratio);
    image.style.width=width*scale+"px";image.style.height=width*scale/ratio+"px";
    $("graphScale").textContent=Math.round(scale*100)+"%";
    $("graphLess").disabled=scale<=1;$("graphMore").disabled=scale>=8;
  }
  function select(i){
    index=(i+plots.length)%plots.length;
    const node=plots[index],group=node.closest("figure,.plots > div");
    const cell=node.closest(".spot-matrix td");
    const title=cell?[cell.parentNode.cells[0].innerText,cell.closest("table").tHead.rows[0].cells[cell.cellIndex].innerText].join(" · "):
      group?.querySelector("figcaption,h3")?.textContent||node.alt||node.getAttribute("aria-label")||node.closest(".floating").tab.textContent;
    $("graphTitle").textContent=(index+1)+" / "+plots.length+"　"+title;
    $("graphLegend").replaceChildren();
    for(const label of group?.querySelectorAll(".legend span,.legend label")??[]){
      const span=reportElement("span",label.innerText);span.style.color=getComputedStyle(label).color;$("graphLegend").append(span);
    }
    for(const id of ["graphNext","graphPrev"])$(id).disabled=plots.length===1;
    image.src=node instanceof HTMLCanvasElement?node.toDataURL("image/png"):node.src;
    image.alt=title;
    const rect=node.getBoundingClientRect();
    ratio=rect.height?rect.width/rect.height:node.width/node.height||1;
    if(curveData.has(node))curveData.set(image,curveData.get(node));
    else curveData.delete(image);
    hint.hidden=true;
    zoom(1);stage.scrollTo(0,0);
  }
  function open(win,node){
    plots=[...win.querySelectorAll(".windowBody canvas,.windowBody img")].filter(el=>el.getClientRects().length&&el.clientWidth);
    if(!plots.length)return status("当前窗口暂无可显示的分析图。");
    dialog.showModal();select(Math.max(0,plots.indexOf(node)));
  }
  $("graphClose").onclick=()=>dialog.close();
  $("graphPrev").onclick=()=>select(index-1);$("graphNext").onclick=()=>select(index+1);
  $("graphFit").onclick=()=>zoom(1);$("graphLess").onclick=()=>zoom(scale/1.4);$("graphMore").onclick=()=>zoom(scale*1.4);
  dialog.onkeydown=e=>{
    if(e.key==="ArrowRight"||e.key==="ArrowLeft"){e.preventDefault();select(index+(e.key==="ArrowRight"?1:-1));}
  };
  dialog.addEventListener("close",()=>{plots=[];curveData.delete(image);image.removeAttribute("src");hint.hidden=true;});
  new ResizeObserver(()=>{if(dialog.open&&plots.length)zoom(scale);}).observe(stage);
  stage.onpointerdown=e=>{
    if(scale<=1||e.button!==0)return;
    e.preventDefault();stage.setPointerCapture(e.pointerId);
    const x=e.clientX+stage.scrollLeft,y=e.clientY+stage.scrollTop;
    stage.onpointermove=move=>{if(stage.hasPointerCapture(move.pointerId))stage.scrollTo(x-move.clientX,y-move.clientY);};
  };
  function read(e){
    const plot=e.target;
    const rect=e.target.getBoundingClientRect();
    const text=curveReading(plot,(e.clientX-rect.left)/rect.width);
    hint.hidden=!text;
    if(!text)return;
    const root=dialog.open?dialog:document.body;
    if(hint.parentNode!==root)root.append(hint);
    hint.textContent="最近采样点　"+curveData.get(plot).axes+"\n"+text;
    hint.style.left=Math.max(4,Math.min(innerWidth-hint.offsetWidth-8,e.clientX+16))+"px";
    const top=e.clientY>hint.offsetHeight+16?e.clientY-hint.offsetHeight-12:e.clientY+12;
    hint.style.top=Math.max(4,Math.min(innerHeight-hint.offsetHeight-8,top))+"px";
  }
  const selector=":is(#analysis,.snapshot,.independentAnalysis) .windowBody :is(canvas,img)";
  document.addEventListener("pointermove",e=>{
    if(e.target===image||curveData.has(e.target))read(e);else hint.hidden=true;
  });
  document.addEventListener("click",e=>{
    if(e.target.matches(selector)&&!e.target.closest("button,a"))open(e.target.closest(".floating"),e.target);
    else if(e.target.closest(".graphOpen"))open(e.target.closest(".floating"));
    hint.hidden=true;
  });
}
