"use strict";

const zernControls={basis:"zernBasis",terms:"zernTerms",obscuration:"zernMask",scan:"zernScan",field_points:"zernPoints"};
function zernikeCount(basis){return basis==="fringe"?37:28;}
function zernikeAxis(scan){return ["+X","-X","+Y","-Y"].includes(scan);}
function showZernikeOptions(view){
  const active=view==="zernike",single=$("zernScan").value==="single";
  for(const id of Object.values(zernControls))$(id).parentElement.hidden=!active;
  if(!active)return;
  $("zernMask").parentElement.hidden=$("zernBasis").value!=="annular";
  $("zernPoints").parentElement.hidden=!zernikeAxis($("zernScan").value);
  $("angle").hidden=!single;
}
function setupZernike(){
  for(const id of Object.values(zernControls))$(id).oninput=()=>{
    if(id==="zernBasis")$("zernTerms").value=zernikeCount($(id).value);
    showZernikeOptions($("view").value);
    analysisConditionChanged("Zernike 拟合条件已改变");
  };
}
function zernikeParameters(){
  const basis=$("zernBasis").value,scan=$("zernScan").value;
  if(!$("zernTerms").checkValidity())throw Error("拟合项数须为 1 至 231 的整数。");
  return {basis,scan,terms:$("zernTerms").valueAsNumber,
    obscuration:basis==="annular"?$("zernMask").valueAsNumber:0,
    field_points:zernikeAxis(scan)?$("zernPoints").valueAsNumber:0};
}

function syncIndependentZernike({basis,terms,obscuration,scan,field_points,field_number,remove_tilt},engine){
  const axis=zernikeAxis(scan.value);
  for(const option of basis.options)
    option.disabled=engine!=="native"&&(axis?option.value==="osa":option.value!=="standard");
  if(basis.selectedOptions[0]?.disabled)basis.value="standard";
  field_number.parentElement.hidden=scan.value!=="single";
  field_points.parentElement.hidden=!axis;
  obscuration.parentElement.hidden=basis.value!=="annular";
  remove_tilt.parentElement.hidden=engine==="zemax";
  remove_tilt.parentElement.firstChild.textContent=engine==="both"?"去除倾斜与活塞 · Optiland":"去除倾斜与活塞";
  terms.max=basis.value==="fringe"?37:231;
}

function zernikeOperand(cell,op,number){
  const settings=op.zernike_settings??{},box=document.createElement("div");
  box.className="operandFormula";
  const label=document.createElement("label"),basis=$("zernBasis").cloneNode(true);
  basis.removeAttribute("id");
  basis.value=settings.basis??"osa";
  label.append("制式",basis);box.append(label);
  function input(title,value,min,integer){
    number(box,title,value,true,integer);
    const field=box.lastElementChild.querySelector("input");
    field.min=min;
    return field;
  }
  const count=input("拟合项数",settings.terms??zernikeCount(basis.value),1,true);
  const j=input("序号 j",op.zernike_j??4,0,true);
  const mask=input("遮拦比 ε",settings.obscuration??0,0,false);
  function update(){
    count.max=basis.value==="fringe"?37:231;
    j.min=basis.value==="osa"?0:1;
    j.max=+j.min+Number(count.value)-1;
    j.title="序号 "+j.min+" 至 "+j.max+" · 保留活塞和倾斜";
    mask.parentElement.hidden=basis.value!=="annular";
    mask.disabled=box.hidden||mask.parentElement.hidden;
  }
  basis.onchange=()=>{ count.value=zernikeCount(basis.value);update(); };
  count.oninput=update;
  cell.append(box);
  return {
    show(active){
      box.hidden=basis.disabled=count.disabled=j.disabled=!active;
      update();
    },
    read(){
      const row={zernike_j:j.valueAsNumber};
      if(basis.value!=="osa"||count.valueAsNumber!==28)
        row.zernike_settings={basis:basis.value,terms:count.valueAsNumber,obscuration:mask.disabled?0:mask.valueAsNumber};
      return row;
    }
  };
}

function zernikeSamplePlot(panel,data){
  const figure=document.createElement("figure"),canvas=document.createElement("canvas");
  canvas.width=720;canvas.height=476;canvas.className="fieldMap";
  const mode=document.createElement("select"),caption=document.createElement("figcaption"),readout=document.createElement("output");
  const names=["追迹 OPD","拟合波前","拟合残差"];
  names.forEach((name,i)=>mode.add(new Option(name,i+3)));
  mode.value="5";mode.setAttribute("aria-label","波前样点图");
  const samples=data.fit_samples,ctx=canvas.getContext("2d"),cx=336,cy=229,radius=206;
  function hslToRgb(h,s,l){
    const c=(1-Math.abs(2*l-1))*s,x=c*(1-Math.abs(((h/60)%2+2)%2-1)),m=l-c/2;
    let r=0,g=0,b=0;
    const hh=((h%360)+360)%360;
    if(hh<60){r=c;g=x;}else if(hh<120){r=x;g=c;}else if(hh<180){g=c;b=x;}
    else if(hh<240){g=x;b=c;}else if(hh<300){r=x;b=c;}else{r=c;b=x;}
    return [Math.round((r+m)*255),Math.round((g+m)*255),Math.round((b+m)*255)];
  }
  function draw(){
    const column=+mode.value,max=samples.reduce((a,s)=>Math.max(a,Math.abs(s[column])),0);
    caption.textContent=data.convention+" · "+data.wavelength_nm+" nm · "+opticalFieldLabel(data)+" · "+
      names[column-3]+" · 蓝负红正 · 色标 ±"+Number(max.toPrecision(6))+" λ";
    ctx.fillStyle="white";ctx.fillRect(0,0,720,476);
    ctx.fillStyle="#e6edf4";ctx.beginPath();ctx.arc(cx,cy,radius,0,2*Math.PI);ctx.fill();
    const N=160,rings=Math.max(data.rings||8,4),maxR=2.35/rings,maxR2=maxR*maxR;
    const cell=Math.max(maxR,0.12),bins=Math.max(4,Math.ceil(2/cell));
    const grid=Array.from({length:bins*bins},()=>[]);
    for(const s of samples){
      const bx=Math.max(0,Math.min(bins-1,Math.floor((s[0]+1)/cell)));
      const by=Math.max(0,Math.min(bins-1,Math.floor((s[1]+1)/cell)));
      grid[by*bins+bx].push(s);
    }
    const off=document.createElement("canvas");
    off.width=N;off.height=N;
    const octx=off.getContext("2d");
    const img=octx.createImageData(N,N);
    const obs2=(data.obscuration||0)*(data.obscuration||0);
    for(let row=0;row<N;row++){
      const py=1-2*(row+0.5)/N;
      const by=Math.max(0,Math.min(bins-1,Math.floor((py+1)/cell)));
      for(let col=0;col<N;col++){
        const px=2*(col+0.5)/N-1;
        const r2=px*px+py*py;
        if(r2>1.005||(obs2>0&&r2<obs2))continue;
        const bx=Math.max(0,Math.min(bins-1,Math.floor((px+1)/cell)));
        let wSum=0,vSum=0,nearest=Infinity,exact=null;
        for(let dy=-1;dy<=1;dy++){
          const ny=by+dy;if(ny<0||ny>=bins)continue;
          for(let dx=-1;dx<=1;dx++){
            const nx=bx+dx;if(nx<0||nx>=bins)continue;
            for(const s of grid[ny*bins+nx]){
              const ddx=px-s[0],ddy=py-s[1],d2=ddx*ddx+ddy*ddy;
              if(d2<nearest)nearest=d2;
              if(d2<1e-10){exact=s[column];break;}
              if(d2<=maxR2){const w=1/(d2*d2+1e-9);wSum+=w;vSum+=w*s[column];}
            }
            if(exact!==null)break;
          }
          if(exact!==null)break;
        }
        if(exact===null&&(wSum===0||nearest>maxR2*0.64))continue;
        const val=exact!==null?exact:vSum/wSum;
        const v=max?Math.max(-1,Math.min(1,val/max)):0;
        const [R,G,B]=hslToRgb(v<0?209:10,0.77,0.96-0.56*Math.abs(v));
        const idx=(row*N+col)*4;
        img.data[idx]=R;img.data[idx+1]=G;img.data[idx+2]=B;img.data[idx+3]=255;
      }
    }
    octx.putImageData(img,0,0);
    ctx.imageSmoothingEnabled=true;
    ctx.drawImage(off,cx-radius,cy-radius,radius*2,radius*2);
    if(data.obscuration){
      ctx.fillStyle="#fff";ctx.beginPath();ctx.arc(cx,cy,radius*data.obscuration,0,2*Math.PI);ctx.fill();
    }
    ctx.strokeStyle="#7892a7";
    for(const r of [1,data.obscuration].filter(Boolean)){
      ctx.beginPath();ctx.arc(cx,cy,radius*r,0,2*Math.PI);ctx.stroke();
    }
    // Vertical colorbar on right
    const barX=602,barTop=49,barH=360;
    for(let i=0;i<=barH;i++){
      const v=1-2*i/barH;
      ctx.fillStyle="hsl("+(v<0?209:10)+" 77% "+(96-56*Math.abs(v))+"%)";
      ctx.fillRect(barX,barTop+i,16,1.5);
    }
    ctx.strokeStyle="#cbd5e1";ctx.strokeRect(barX,barTop,16,barH);
    ctx.fillStyle="#314960";ctx.font="14px sans-serif";ctx.textAlign="left";
    ctx.fillText("+"+Number(max.toPrecision(4))+" λ",barX+22,barTop+6);
    ctx.fillText("0 λ",barX+22,barTop+barH/2+5);
    ctx.fillText("-"+Number(max.toPrecision(4))+" λ",barX+22,barTop+barH+4);
    ctx.font="16px sans-serif";ctx.fillText("+Py",cx-14,17);ctx.fillText("+Px",cx+radius+9,cy+5);
    ctx.fillText("−Px",cx-radius-46,cy+5);ctx.fillText("−Py",cx-15,457);
    readout.textContent="连续渲染通光瞳面，移入查看样点值。";
  }
  canvas.onpointermove=e=>{
    const rect=canvas.getBoundingClientRect();
    const x=((e.clientX-rect.left)*720/rect.width-cx)/radius, y=(cy-(e.clientY-rect.top)*476/rect.height)/radius;
    let d=(9/radius)**2, hit;
    for(const s of samples){
      const distance=(s[0]-x)**2+(s[1]-y)**2;
      if(distance<d){d=distance;hit=s;}
    }
    readout.textContent=hit?"P("+hit[0].toFixed(4)+", "+hit[1].toFixed(4)+") · "+
      names.map((n,i)=>n+" "+Number(hit[i+3].toPrecision(6))+" λ").join(" · "):"附近无有效样点";
  };
  mode.onchange=draw;
  figure.append(caption,canvas,readout);
  panel.append(bar(mode,control("样点 CSV",()=>saveTableCsv("Zernike-样点",
    ["制式","拟合项数","遮拦比","波长 nm",...waveFieldColumns,"去活塞和倾斜","Px","Py","原始权重","OPD λ","拟合 λ","残差 λ"],
    samples.map(s=>[data.convention,data.terms,data.obscuration,data.wavelength_nm,...waveFieldValues(data),data.remove_tilt,...s])))),figure);
  draw();
}

function zernikeTermPicker(controls,numbers,basis,draw){
  const choose=document.createElement("input"),error=document.createElement("output");
  choose.setAttribute("aria-label","绘图项编号");choose.placeholder="例如 4,7-9";
  const preferred=basis==="osa"?[4,7,8,12]:basis==="fringe"?[4,7,8,9]:[4,7,8,11];
  const selected=numbers.filter(j=>preferred.includes(j));
  choose.value=(selected.length?selected:numbers.slice(0,4)).join(",");
  choose.onchange=draw;
  controls.append("绘图项 j",choose,control("绘制",draw),error);
  return ()=>{
    error.textContent="";
    const ids=new Set();
    for(const part of choose.value.trim().split(/[，,\s]+/)){
      const m=part.match(/^(\d+)(?:-(\d+))?$/);
      if(!m||+m[1]>+(m[2]??m[1])||+m[1]<numbers[0]||+(m[2]??m[1])>numbers.at(-1)){
        error.textContent="请输入 "+numbers[0]+" 至 "+numbers.at(-1)+" 内的编号或范围";return;
      }
      for(let j=+m[1];j<=+(m[2]??m[1]);j++)ids.add(j);
    }
    if([...ids].some(j=>!numbers.includes(j))){error.textContent="原记录缺少所选系数，请按表内编号选择。";return;}
    return ids;
  };
}

function drawZernike(panel,data){
  const rows=data.fields??[data],scan=!!data.fields,valid=rows.filter(r=>!r.error);
  const num=v=>Number.isFinite(v)?Number(v.toPrecision(8)):"—";
  const title=data.convention+" · "+(data.terms??data.coefficients.length)+" 项 · "+data.wavelength_nm+" nm";
  const summary=[zernikeAxis(data.scan)?data.scan+" 物方幅值":"视场","Hx","Hy","通过 / 发射","有效权重","OPD RMS λ","残差 RMS λ","残差 PV λ","条件数","参考球采样半径 mm","失效原因"];
  const summaryRow=r=>[opticalFieldLabel(r),r.hx,r.hy,r.launched==null?"—":r.arrived+" / "+r.launched,
    r.valid_weight,r.rms_waves,r.residual_waves,r.residual_pv_waves,r.condition,r.reference_radius_mm,r.error??""];
  const columns=["j","径向阶 n","方位阶 m","系数 λ","系数 nm"];
  const coefficient=t=>[t.j,t.n,t.m,t.waves,t.nm??t.waves*data.wavelength_nm];
  const meta=[data.convention,data.terms??data.coefficients.length,data.normalization,data.obscuration??0,data.wavelength_nm,
    data.scan??"single",data.sampling??"hexapolar",data.rings,data.remove_tilt,data.reference,data.pupil_reference,
    ...(data.cone_sampling?[data.cone_sampling,data.half_angle_deg]:[])];
  function exportRows(){
    const values=rows.flatMap(r=>{
      const point=zernikeAxis(data.scan)?[r.field_deg,r.field_unit??"°",r.hx,r.hy]:waveFieldValues(r);
      const head=[...meta,...point,...summaryRow(r).slice(3)];
      return r.error?[[...head,...columns.map(()=>null)]]:r.coefficients.map(t=>[...head,...coefficient(t)]);
    });
    saveTableCsv("Zernike-"+(data.basis??"osa"),["编号标准","拟合项数","归一化","遮拦比","波长 nm","方向","采样","环数",
      "去除倾斜与活塞","参考基准","出瞳基准",...(data.cone_sampling?["光锥采样","半锥角 °"]:[]),
      ...(zernikeAxis(data.scan)?["物方幅值","视场单位","Hx","Hy"]:waveFieldColumns),...summary.slice(3),...columns],values);
  }
  panel.append(bar(title,control("导出 Zernike 系数 CSV",exportRows)));
  panel.append(bar(data.normalization??"单位圆 RMS 归一",data.basis==="annular"?"ε = "+data.obscuration:"",
    data.sampling==="gaussian_quad"?"高斯求积":data.cone_sampling?"六角环":"六角环等权",data.rings+" 环",data.pupil_reference==="YZ"?"主光线参考球 · YZ 出瞳":"主光线参考球",
    data.cone_sampling?coneSamplingLabel(data.cone_sampling)+" · "+data.half_angle_deg+"° · 立体角加权":"",
    data.remove_tilt?"已去活塞和倾斜":"保留活塞和倾斜",scan?(data.scan==="fields"?"":data.scan+" · ")+data.field_sampling:""));
  if(!valid.length){analysisTable(summary,rows.map(summaryRow),panel);return;}
  const graph=document.createElement("div"),table=document.createElement("div"),picker=document.createElement("select");
  const unit=document.createElement("select");
  unit.setAttribute("aria-label","系数单位");
  unit.add(new Option("波数 λ","waves"));unit.add(new Option("光程 nm","nm"));
  const terms=valid[0].coefficients;
  const value=t=>unit.value==="nm"?t.nm??t.waves*data.wavelength_nm:t.waves;
  const controls=bar(unit);
  const selection=scan?zernikeTermPicker(controls,terms.map(t=>t.j),data.basis,draw):null;
  function draw(){
    graph.replaceChildren();
    const label=unit.value==="waves"?"λ":"nm";
    if(!scan){
      chart(title+" · "+opticalFieldLabel(data)+" · 系数 "+label+" / j",terms.map(t=>t.j),[{name:"系数",y:terms.map(value)}],graph);
      return;
    }
    const ids=selection();
    if(!ids)return;
    const curves=terms.flatMap((t,i)=>ids.has(t.j)?[{name:"j="+t.j+" ("+t.n+", "+t.m+")",
      y:rows.map(r=>r.error?null:value(r.coefficients[i]))}]:[]);
    const byField=data.scan==="fields";
    const axis=byField?"系统场号":data.scan+" 物方幅值 "+(rows[0].field_unit??"°");
    chart(title+" · "+axis+" · 系数 "+label,rows.map(r=>byField?r.field_number:r.field_deg),curves,graph);
  }
  unit.onchange=draw;
  panel.append(controls,graph);
  draw();
  if(data.fit_samples)zernikeSamplePlot(panel,data);
  analysisTable(summary,rows.map(r=>summaryRow(r).map(v=>typeof v==="string"?v:num(v))),panel);
  picker.setAttribute("aria-label","查看系数的视场");
  valid.forEach((r,i)=>picker.add(new Option(opticalFieldLabel(r),i)));
  if(scan)panel.append(bar("逐项系数",picker));
  picker.onchange=()=>{
    table.replaceChildren();
    analysisTable(columns,valid[+picker.value].coefficients.map(t=>coefficient(t).map(num)),table);
  };
  picker.onchange();panel.append(table);
}
