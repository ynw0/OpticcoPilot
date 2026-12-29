"use strict";

// 使用追迹引擎返回的局部通光图。位图最上方为 +Y，格内判定仅用于显示。
function apertureCanvas({size,bits}) {
  const canvas=document.createElement("canvas");
  canvas.width=canvas.height=size;
  const bytes=atob(bits), ctx=canvas.getContext("2d");
  const image=ctx.createImageData(size,size);
  for(let i=0;i<size*size;i++) {
    if(!(bytes.charCodeAt(i>>3)&(128>>(i%8))))image.data.set([193,206,219,195],i*4);
  }
  ctx.putImageData(image,0,0);
  return canvas;
}

function surfaceApertureEditor(fieldset,surface) {
  const sections=document.createElement("div"), preview=document.createElement("figure");
  const list=document.createElement("div"), message=reportElement("small",""), error=reportElement("div","");
  error.className="error";
  sections.className="regionEditor";
  const kind=document.createElement("select");
  kind.setAttribute("aria-label","添加孔径类型");
  const shapes={circle:"圆形 / 环形",rectangle:"矩形",ellipse:"椭圆",polygon:"多边形",spider:"支架遮光"};
  for(const [value,title] of Object.entries(shapes))kind.add(new Option(title,value));
  const labels={radius_mm:"外半径",inner_mm:"内半径",half_x_mm:"X 半宽",half_y_mm:"Y 半宽",
    width_mm:"臂宽",arms:"臂数",offset_x_mm:"偏心 X",offset_y_mm:"偏心 Y",rotation_deg:"旋转 °"};
  function changed(){
    preview.replaceChildren();
    error.textContent="";
    message.textContent=list.children.length?"从上到下组合，最终限制在净半口径内。长度 mm，旋转中心为区域偏心点。":"仅使用净半口径外圆。";
  }
  function add(item) {
    const row=document.createElement("section"), op=document.createElement("select");
    op.setAttribute("aria-label","区域运算");
    op.add(new Option("通光 · 交集","intersect"));
    op.add(new Option("通光 · 并集","union"));
    op.add(new Option("遮光 · 减去","subtract"));
    op.value=item.operation??"intersect";
    op.hidden=item.shape==="spider";
    const inputs={}, sizes={circle:["radius_mm","inner_mm"],ellipse:["half_x_mm","half_y_mm"],
      rectangle:["half_x_mm","half_y_mm"],spider:["width_mm","arms"],polygon:[]};
    const fields=bar();
    for(const key of [...sizes[item.shape],"offset_x_mm","offset_y_mm",...(item.shape==="circle"?[]:["rotation_deg"])]){
      const input=document.createElement("input"), label=reportElement("label",labels[key]);
      Object.assign(input,{type:"number",step:key==="arms"?"1":"any",required:true,
        value:item[key]??(["inner_mm","offset_x_mm","offset_y_mm","rotation_deg"].includes(key)?0:"")});
      inputs[key]=input;
      label.append(input);
      fields.append(label);
    }
    row.append(bar(reportElement("strong",shapes[item.shape]),op,
      control("上移",()=>{if(row.previousElementSibling){row.previousElementSibling.before(row);changed();}}),
      control("下移",()=>{if(row.nextElementSibling){row.nextElementSibling.after(row);changed();}}),
      control("移除",()=>{row.remove();changed();})),fields);
    let polygon;
    if(item.shape==="polygon"){
      polygon=document.createElement("textarea");
      polygon.rows=4;
      polygon.required=true;
      polygon.value=(item.vertices_mm??[]).map(xy=>xy.join(", ")).join("\n");
      polygon.placeholder="按边界顺序输入顶点，每行一对 X, Y（mm）";
      polygon.setAttribute("aria-label","多边形顶点坐标");
      row.append(polygon);
    }
    row.readRegion=()=>{
      const region={shape:item.shape,operation:op.value};
      for(const [key,input] of Object.entries(inputs))region[key]=input.valueAsNumber;
      if(polygon)region.vertices_mm=polygon.value.trim().split(/[\n;；]+/).map(line=>
        line.trim().split(/[\s,，]+/).map(value=>value===""?null:Number(value)));
      return region;
    };
    list.append(row);
    changed();
  }
  const readRegions=()=>Array.from(list.children,row=>row.readRegion());
  async function show(){
    if(preview.childElementCount)return;
    const body={clear:surface.clear,apertures:readRegions()};
    const map=await request("aperture-preview",body);
    if(JSON.stringify(body.apertures)!==JSON.stringify(readRegions()))return;
    preview.replaceChildren(apertureCanvas(map),reportElement("figcaption","白色通光 · 上 +Y，右 +X\n净半口径 "+body.clear+" mm"));
  }
  const refresh=control("预览通光区",notice(error,show));
  fieldset.append(bar(kind,control("添加区域",()=>add({shape:kind.value})),refresh),message,error,sections);
  sections.append(list,preview);
  list.oninput=changed;
  changed();
  (surface.apertures??[]).forEach(add);
  if(list.children.length)refresh.click();
  return {readRegions,show};
}
