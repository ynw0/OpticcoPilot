"use strict";

const fullFieldControls=["field_shape","x_points","y_points","half_x","half_y","fit_terms","term"];
function fullFieldParameters(){
  return Object.fromEntries(fullFieldControls.map(id=>{
    const field=$(id);
    if(!field.checkValidity())throw Error("请检查 "+analysisPresetLabel(id));
    return [id,field.type==="number"?field.valueAsNumber:field.value];
  }));
}

function drawFullField(panel,data){
  const s=data.settings,points=data.points,nx=data.x.length,ny=data.y.length;
  const num=v=>Number.isFinite(v)?String(Number(v.toPrecision(6))):"—";
  const modes={defocus:"离焦 Z4",astigmatism:"初级像散",coma:"初级彗差",term:"指定项 Z"+s.term};
  const labels={absolute:"原始值",relative:"相对场均值",mean:"场均值"};
  const field=data.unit==="°"?"场角 °":"物高 mm";
  const reason=p=>p.error??({shape:"椭圆外",field:"归一化视场外"}[p.excluded]??"");
  const terms=data.columns.map(t=>"Z"+t.j);
  const components=["defocus","astigmatism","astigmatism_deg","coma","coma_deg","term"];
  function exportPoints(){
    const heading=["谱线 nm","中心场 °","场形","X 点数","Y 点数","X 半宽 "+data.unit,"Y 半宽 "+data.unit,
      "拟合项数","瞳环","去活塞倾斜","X "+field,"Y "+field,"Hx","Hy","状态","主光线 X mm","主光线 Y mm",
      "到达","发射","有效权重","OPD RMS λ","残差 RMS λ","残差 PV λ","条件数",...terms.map(t=>t+" λ"),
      ...["原始","相对","场均"].flatMap(m=>["离焦 λ","像散 λ","像散 °","彗差 λ","彗差 °","Z"+s.term+" λ"].map(t=>m+t))];
    const rows=points.map(p=>[data.wavelength_nm,s.field_deg,s.field_shape,nx,ny,s.half_x||data.limit,s.half_y||data.limit,
      s.fit_terms,s.rings,s.remove_tilt,p.x,p.y,p.hx,p.hy,reason(p)||"有效",p.chief_mm?.[0],p.chief_mm?.[1],
      p.arrived,p.launched,p.valid_weight,p.rms_waves,p.residual_waves,p.residual_pv_waves,p.condition,
      ...terms.map((_,i)=>p.z_waves?.[i]),...[p.absolute,p.relative,p.absolute&&data.mean].flatMap(m=>components.map(k=>m?.[k]))]);
    saveTableCsv("全视场像差-"+data.wavelength_nm+"nm",heading,rows);
  }
  function choose(label,choices,value){
    const el=document.createElement("select");el.setAttribute("aria-label",label);
    for(const [id,name] of Object.entries(choices))el.add(new Option(name,id));
    el.value=value;el.onchange=draw;return el;
  }
  const metric=choose("像差",modes,"astigmatism"),mode=choose("相对基准",labels,"absolute");
  const palette=choose("绘图方式",{color:"伪彩色",reverse:"反伪彩色",gray:"灰度",negative:"反灰度",glyph:"方向图标"},"color");
  const unit=choose("系数单位",{waves:"λ",nm:"nm"},"waves");
  const caption=reportElement("figcaption",""),figure=document.createElement("figure"),canvas=document.createElement("canvas");
  canvas.className="fieldMap";canvas.width=920;canvas.height=720;canvas.tabIndex=0;
  canvas.setAttribute("aria-label","全视场像差图，方向键切换场点");
  const probe=reportElement("output","");probe.className="fieldProbe";
  const failed=data.requested-data.valid;
  panel.append(bar(reportElement("strong","实光线波前 · "+data.wavelength_nm+" nm"),metric,mode,palette,unit,
    control("逐点 CSV",exportPoints)),bar("中心场 "+s.field_deg+"°",s.field_shape==="ellipse"?"椭圆":"矩形",
    nx+" × "+ny,"高斯求积 "+s.rings+" 环",data.basis+" · "+s.fit_terms+" 项",s.remove_tilt?"已去活塞和倾斜":"保留活塞和倾斜"));
  figure.append(caption,canvas,probe);panel.append(figure);
  const ctx=canvas.getContext("2d");
  const dx=data.x[1]-data.x[0],dy=data.y[1]-data.y[0],scale=Math.min(600/(nx*dx),570/(ny*dy));
  const w=dx*scale,h=dy*scale,left=395-w*nx/2,top=337-h*ny/2;
  const x=i=>left+(i+.5)*w,y=j=>top+(ny-j-.5)*h;
  const factor=()=>unit.value==="waves"?1:data.wavelength_nm;
  const selected=p=>p.absolute&&(mode.value==="mean"?data.mean:p[mode.value]);
  let at=Math.floor(ny/2)*nx+Math.floor(nx/2);
  function inspect(i){
    at=i;
    const p=points[i],v=selected(p);
    const pos="X "+num(p.x)+"　Y "+num(p.y)+" "+data.unit+"　·　Hx "+num(p.hx)+"　Hy "+num(p.hy);
    if(!v){probe.textContent=pos+"　"+reason(p);return;}
    const values=Object.entries(modes).map(([key,name])=>name+" "+num(v[key]*factor())+" "+unit.selectedOptions[0].text+
      (Number.isFinite(v[key+"_deg"])?" @ "+num(v[key+"_deg"])+"°":""));
    probe.textContent=pos+"　主光线落点 ("+p.chief_mm.map(num).join(", ")+") mm\n"+values.join("　")+"\n原始系数 λ　"+terms.map((t,j)=>t+" "+num(p.z_waves[j])).join("　")+
      "\n通光 "+p.arrived+" / "+p.launched+"　有效权重 "+num(p.valid_weight)+"　OPD RMS "+num(p.rms_waves)+
      " λ　残差 RMS "+num(p.residual_waves)+" λ　条件数 "+num(p.condition);
  }
  canvas.onpointermove=canvas.onpointerdown=e=>{
    const rect=canvas.getBoundingClientRect();
    const i=Math.floor(((e.clientX-rect.left)*canvas.width/rect.width-left)/w);
    const j=ny-1-Math.floor(((e.clientY-rect.top)*canvas.height/rect.height-top)/h);
    if(i>=0&&i<nx&&j>=0&&j<ny)inspect(j*nx+i);
  };
  canvas.onkeydown=e=>{
    const d={ArrowUp:[0,1],ArrowDown:[0,-1],ArrowLeft:[-1,0],ArrowRight:[1,0]}[e.key];
    if(!d)return;
    e.preventDefault();e.stopPropagation();
    const {ix,iy}=points[at],i=ix+d[0],j=iy+d[1];
    if(i>=0&&i<nx&&j>=0&&j<ny)inspect(j*nx+i);
  };
  function glyph(cx,cy,key,value,angle){
    const r=.41*Math.min(w,h)*Math.abs(value);
    if(!r)return;
    ctx.save();ctx.translate(cx,cy);ctx.rotate(-angle*Math.PI/180);
    ctx.strokeStyle=ctx.fillStyle=value<0?"#bc522e":"#075f9d";ctx.lineWidth=2;
    ctx.beginPath();
    if(key==="astigmatism"){
      ctx.moveTo(-r,0);ctx.lineTo(r,0);ctx.stroke();
    }else if(key==="coma"){
      ctx.moveTo(-r,0);ctx.lineTo(r,-r*.42);ctx.lineTo(r,r*.42);ctx.closePath();ctx.fill();
    }else{
      ctx.arc(0,0,r,0,2*Math.PI);ctx.stroke();
    }
    ctx.restore();
  }
  function draw(){
    const k=metric.value,vector=k==="coma"||k==="astigmatism",icon=palette.value==="glyph";
    const u=unit.selectedOptions[0].text;
    const max=data.valid?Math.abs(mode.value==="mean"?data.mean[k]:data.peaks[mode.value][k].waves):0;
    const color=t=>{
      if(["reverse","negative"].includes(palette.value))t=1-t;
      if(["gray","negative"].includes(palette.value))return "hsl(0 0% "+(8+88*t)+"%)";
      if(vector)return "hsl("+(219-196*t)+" 76% "+(27+31*t)+"%)";
      return "hsl("+(t<.5?211:15)+" 75% "+(97-60*Math.abs(2*t-1))+"%)";
    };
    const label=modes[k]+" · "+labels[mode.value]+" · "+u;
    caption.textContent=label+"　有效 "+data.valid+" / "+data.requested+"　失败 "+failed+
      "　形状外 "+data.excluded.shape+"　场界外 "+data.excluded.field;
    ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.textAlign="center";ctx.fillStyle="#18394e";ctx.font="bold 20px sans-serif";
    ctx.fillText(label+"　"+data.wavelength_nm+" nm",395,28);
    if(!icon&&typeof drawSmoothFieldGrid==="function"&&nx===ny){
      const gridVals=Array.from({length:ny},()=>Array(nx).fill(NaN));
      for(const p of points){
        const a=selected(p);
        if(!p.error&&!p.excluded&&a)gridVals[p.iy][p.ix]=Math.max(0,Math.min(1,vector?(max?a[k]/max:0):0.5+0.5*(max?a[k]/max:0)));
      }
      drawSmoothFieldGrid(ctx,nx,gridVals,left,top,w*nx,h*ny,t=>{
        const tt=["reverse","negative"].includes(palette.value)?1-t:t;
        if(["gray","negative"].includes(palette.value))return [0,0,0.08+0.88*tt];
        if(vector)return [219-196*tt,0.76,0.27+0.31*tt];
        return [tt<0.5?211:15,0.75,0.97-0.60*Math.abs(2*tt-1)];
      });
      for(const p of points){
        if(!p.error&&!p.excluded)continue;
        const cx=x(p.ix),cy=y(p.iy);
        ctx.fillStyle=p.error?"#f9ced1":"#e6edf2";
        ctx.fillRect(cx-w/2,cy-h/2,w+.3,h+.3);
        if(p.error){
          ctx.strokeStyle="#a73443";ctx.lineWidth=1.6;ctx.beginPath();
          for(const sign of [-1,1]){ctx.moveTo(cx-w*.28,cy+sign*h*.28);ctx.lineTo(cx+w*.28,cy-sign*h*.28);}
          ctx.stroke();
        }
      }
    }else{
      for(const p of points){
        const a=selected(p),cx=x(p.ix),cy=y(p.iy),ratio=a&&max?a[k]/max:0;
        ctx.fillStyle=p.error?"#f9ced1":p.excluded?"#e6edf2":icon?"#f6fafc":color(vector?ratio:.5+.5*ratio);
        ctx.fillRect(cx-w/2,cy-h/2,w+.3,h+.3);
        if(p.error){
          ctx.strokeStyle="#a73443";ctx.lineWidth=1.6;ctx.beginPath();
          for(const sign of [-1,1]){ctx.moveTo(cx-w*.28,cy+sign*h*.28);ctx.lineTo(cx+w*.28,cy-sign*h*.28);}
          ctx.stroke();
        }else if(icon&&a)glyph(cx,cy,k,ratio,a[k+"_deg"]??0);
      }
    }
    ctx.strokeStyle="#90a9bc";ctx.lineWidth=1;ctx.strokeRect(left,top,w*nx,h*ny);
    ctx.font="16px sans-serif";ctx.fillStyle="#234257";ctx.textAlign="center";
    for(const i of [0,(nx-1)/2,nx-1])ctx.fillText(num(data.x[0]+i*dx),x(i),top+h*ny+25);
    ctx.fillText("X "+field,395,680);
    ctx.textAlign="right";
    for(const j of [0,(ny-1)/2,ny-1])ctx.fillText(num(data.y[0]+j*dy),left-10,y(j)+5);
    ctx.textAlign="left";ctx.fillText("Y "+field,14,32);
    if(data.valid&&icon){
      ctx.fillText("满刻度",732,232);ctx.fillText(num(max*factor())+" "+u,732,262);
      ctx.fillText(vector?(k==="coma"?"宽端为彗尾":"线段为像散轴"):"蓝正 · 橙负",732,304);
    }else if(data.valid){
      for(let i=0;i<=360;i++){
        ctx.fillStyle=color(max?1-i/360:vector?0:.5);ctx.fillRect(739,135+i,20,1.1);
      }
      ctx.fillStyle="#234257";ctx.fillText(u,739,117);
      for(const t of max?[0,.25,.5,.75,1]:[.5])
        ctx.fillText(num(max*factor()*(vector?t:2*t-1)),771,500-360*t);
    }
    ctx.fillStyle="#566f83";ctx.fillText("灰格 · 域外",733,568);ctx.fillText("红叉 · 失效",733,596);
    ctx.fillText("有效 "+data.valid+" / "+data.requested,733,624);
    inspect(at);
  }
  draw();
  panel.append(reportElement("p",data.note+"　移动指针或用方向键读数。方向角从 +X 向 +Y 为正。"));
  if(data.valid){
    const rows=Object.entries(modes).map(([key,name])=>{
      const peak=data.peaks.absolute[key],delta=data.peaks.relative[key];
      return [name,peak.waves,peak.x,peak.y,peak.angle_deg,data.mean[key],data.mean[key+"_deg"],
        delta.waves,delta.x,delta.y,delta.angle_deg];
    });
    opticalTable(panel,"实光线 · 绝对值最大格点及场均值",["像差","峰值 λ","X "+data.unit,"Y "+data.unit,"方向 °",
      "场均 λ","场均方向 °","相对峰值 λ","相对 X "+data.unit,"相对 Y "+data.unit,"相对方向 °"],rows);
    const r=data.max_residual;
    panel.append(reportElement("p","最大拟合残差 RMS "+num(r.residual_waves)+" λ　X "+num(r.x)+"　Y "+num(r.y)+" "+data.unit+
      "　矩阵条件数 "+num(r.condition)));
  }
  if(failed){
    const failures=document.createElement("details");
    failures.append(reportElement("summary","未成功拟合的场点 · "+failed+" 个"));
    failures.ontoggle=()=>{
      if(failures.open&&failures.childElementCount===1)opticalTable(failures,"失效场点",
        ["X "+field,"Y "+field,"到达","发射","原因"],points.filter(p=>p.error).map(p=>[p.x,p.y,p.arrived,p.launched,p.error]));
    };
    panel.append(failures);
  }
  const approx=document.createElement("details");
  approx.append(reportElement("summary","赛德尔三级近似 · 镜头最大场 · mm"));
  if(data.seidel){
    approx.append(reportElement("p",data.seidel.note));
    showSeidelTable(approx,data.seidel,data.wavelength_nm);
  }else approx.append(reportElement("p",data.seidel_error));
  panel.append(approx);
}
