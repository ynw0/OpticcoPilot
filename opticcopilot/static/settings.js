"use strict";

// 模型口令只跟随当前页面的对话请求。配置、记忆和工程各自独立存放。
let modelKey = "", serverModel = "";
const preferences = {
  endpoint:"", model:"", instructions:"", disabled_tools:[], memory:[], useMemory:false,
  accent:"blue", density:"normal", motion:true, plugins:[],
  ...JSON.parse(localStorage.getItem("optic.preferences") || "{}")
};
function assistantOptions() {
  const {endpoint,model,instructions,disabled_tools,memory,useMemory} = preferences;
  return {endpoint,model,instructions,disabled_tools,memory:useMemory ? memory.filter(m=>m.on).map(m=>m.text):[]};
}
function agentBusy(yes) {
  document.body.classList.toggle("thinking",yes);
  $("orbState").textContent = yes ? "计算中" : "设计助手";
}
function applyPreferences(defaultModel=serverModel) {
  serverModel=defaultModel;
  document.body.dataset.accent=preferences.accent;
  document.body.dataset.density=preferences.density;
  document.body.classList.toggle("still",!preferences.motion);
  $("model").textContent=preferences.model || serverModel || "未配置模型";
}
function storePreferences(changes) {
  localStorage.setItem("optic.preferences",JSON.stringify({...preferences,...changes}));
  Object.assign(preferences,changes);
  applyPreferences();
}
function control(text,action) {
  const button=document.createElement("button");
  button.type="button";
  button.textContent=text;
  button.onclick=action;
  return button;
}
function bar(...items) {
  const div=document.createElement("div");
  div.className="bar";
  div.append(...items);
  return div;
}
function notice(target,action) {
  return async () => {
    target.textContent="";
    try { await action(); }
    catch (e) { target.textContent=e.message; }
  };
}
async function settingsDialog(page,initial="") {
  const panel=info("系统设置");
  panel.className="panel settings";
  const tabs=bar();
  for (const [key,title] of Object.entries({model:"模型",personal:"个性化",tools:"工具权限",plugins:"插件",memory:"记忆"})) {
    const item=control(title,()=>settingsDialog(key));
    if (page===key) item.className="primary";
    tabs.append(item);
  }
  const form=document.createElement("form"), error=document.createElement("p");
  error.className="error";
  panel.append(tabs,form,error);
  const p=preferences;
  let save;
  if (page==="model") {
    form.innerHTML='<label>服务地址<input name="endpoint" type="url" placeholder="http://127.0.0.1:11434/v1"></label>'+
      '<label>模型名称<input name="model" placeholder="填写服务端模型 ID"></label>'+
      '<label>API 密钥<input name="secret" type="password" autocomplete="off" placeholder="仅在当前页面有效"></label>'+
      '<p>使用兼容 OpenAI 的基础地址。对话、设计数据和启用的记忆会发送至该地址。更换地址时需重新填写密钥。</p>';
    const f=form.elements;
    f.endpoint.value=p.endpoint;
    f.model.value=p.model;
    f.model.placeholder=serverModel || "填写服务端模型 ID";
    f.secret.value=modelKey;
    f.endpoint.oninput=()=>{ f.secret.value=""; };
    form.append(control("使用服务端配置",()=>{ f.endpoint.value=f.model.value=f.secret.value=""; }));
    save=()=>{
      const endpoint=f.endpoint.value.trim().replace(/\/+$/,""),model=f.model.value.trim();
      if (endpoint) {
        const url=new URL(endpoint);
        if (!["http:","https:"].includes(url.protocol) || url.username || url.password || url.search || url.hash)
          throw Error("请输入不含账户、密钥或查询参数的 HTTP(S) 地址。");
        if (!model) throw Error("请输入模型名称。");
      } else if (f.secret.value) throw Error("输入页面密钥时请同时指定服务地址。");
      storePreferences({endpoint,model});
      modelKey=endpoint ? f.secret.value.trim() : "";
    };
    $("workspaceInfo").addEventListener("close",()=>{f.secret.value="";},{once:true});
  } else if (page==="personal") {
    form.innerHTML='<label>主题色<select name="accent"><option value="blue">光谱蓝</option><option value="jade">孔雀青</option><option value="indigo">靛青</option></select></label>'+
      '<label>表格密度<select name="density"><option value="normal">标准</option><option value="compact">紧凑</option><option value="airy">宽松</option></select></label>'+
      '<label class="inline"><input name="motion" type="checkbox">光球动效</label>'+
      '<label>对澄光的偏好<textarea rows="5" name="instructions" maxlength="2000" placeholder="例如，先列最差视场和不合格项，给出可调整的变量。"></textarea></label>';
    const f=form.elements;
    for (const k of ["accent","density","instructions"]) f[k].value=p[k];
    f.motion.checked=p.motion;
    save=()=>storePreferences({motion:f.motion.checked,accent:f.accent.value,density:f.density.value,instructions:f.instructions.value.trim()});
  } else if (page==="memory") {
    form.innerHTML='<label class="inline"><input type="checkbox" name="enabled">在新请求中使用勾选的记忆</label><p>仅保存在此浏览器。关闭后不再附加这些记忆，已有对话内容仍可作为上下文。</p>';
    const items=structuredClone(p.memory);
    form.elements.enabled.checked=p.useMemory;
    const list=document.createElement("div");
    function draw() {
      list.replaceChildren();
      for (const item of items) {
        const on=document.createElement("input"), note=document.createElement("textarea");
        on.type="checkbox"; on.checked=item.on; on.title="启用这条记忆";
        on.onchange=()=>item.on=on.checked;
        note.rows=2; note.value=item.text; note.placeholder="输入偏好、材料限制或常用指标";
        note.oninput=()=>item.text=note.value;
        list.append(bar(on,note,control("删除",()=>{items.splice(items.indexOf(item),1);draw();})));
      }
    }
    if (initial || !items.length) items.unshift({on:true,text:initial});
    draw();
    form.append(list,control("＋ 新增记忆",()=>{items.push({on:true,text:""});draw();list.lastChild.querySelector("textarea").focus();}));
    save=()=>{
      const memory=items.filter(i=>i.text.trim());
      if (memory.length>40 || memory.reduce((n,m)=>n+m.text.length,0)>12000) throw Error("最多 40 条记忆，共 12000 字。");
      storePreferences({memory,useMemory:form.elements.enabled.checked});
    };
  } else if (page==="tools") {
    form.append("允许澄光调用的工具。手动设计仍可使用全部工具。");
    const tools=await request("tools").catch(e=>{error.textContent=e.message;});
    if (!tools || !form.isConnected) return;
    const list=document.createElement("div");
    list.className="toolList";
    const toggle=on=>{for (const c of list.querySelectorAll("input")) c.checked=on;};
    form.append(bar(control("全选",()=>toggle(true)),control("全关",()=>toggle(false))),list);
    for (const [name,schema] of Object.entries(tools)) {
      const box=document.createElement("input"), label=document.createElement("label");
      box.type="checkbox"; box.value=name; box.checked=!p.disabled_tools.includes(name);
      label.append(box,name+"　"+schema.description);
      list.append(label);
    }
    save=()=>storePreferences({disabled_tools:Array.from(list.querySelectorAll("input:not(:checked)"),el=>el.value)});
  } else return pluginPanel(form,error);
  const submit=document.createElement("button");
  submit.className="primary";
  submit.textContent="保存";
  form.append(submit);
  form.onsubmit=e=>{
    e.preventDefault();
    notice(error,()=>{save();$("workspaceInfo").close();status("设置已保存");})();
  };
}

const builtInPlugins=[
  {name:"多色成像与能量",steps:[
    {tool:"engineering",args:{kind:"poly_mtf",frequency:100}},
    {tool:"engineering",args:{kind:"fft_sections"}}
  ]},
  {name:"轴上波前与像差",steps:[
    {tool:"wavefront",args:{remove_tilt:true}},{tool:"aberrations",args:{}}
  ]}
];
async function pluginPanel(panel,error) {
  panel.append("分析插件按顺序调用已登记的计算工具。可导入或导出 JSON，不加载外部脚本。");
  panel.onsubmit=e=>e.preventDefault();
  const tools=await request("tools").catch(e=>{error.textContent=e.message;});
  if (!tools || !panel.isConnected) return;
  const allowed=Object.keys(tools).filter(k=>tools[k].requires_lens && !["optimize","substitute","tolerance","tolerance_replay","sensitivity","scan"].includes(k));
  const upload=document.createElement("input"), list=document.createElement("div");
  upload.type="file"; upload.accept=".json";
  const draw=()=>{
    list.replaceChildren();
    for (const plugin of [...builtInPlugins,...preferences.plugins]) {
      const row=bar(plugin.name,control("运行",notice(error,()=>runPlugin(plugin))),
        control("导出",()=>download(plugin,plugin.name)));
      if (!builtInPlugins.includes(plugin))
        row.append(control("卸载",notice(error,()=>{
          storePreferences({plugins:preferences.plugins.filter(x=>x!==plugin)});draw();
        })));
      list.append(row);
    }
  };
  upload.onchange=notice(error,async()=>{
    if (!upload.files.length) return;
    const data=JSON.parse(await upload.files[0].text());
    if (typeof data.name!=="string" || !data.name.trim() || !Array.isArray(data.steps) || !data.steps.length ||
        data.steps.some(s=>!allowed.includes(s.tool) || !s.args || typeof s.args!=="object" || Array.isArray(s.args)))
      throw Error("插件需要 name 和 steps，每步填写受支持的 tool 及 args。");
    if ([...builtInPlugins,...preferences.plugins].some(p=>p.name===data.name)) throw Error("已存在同名插件。");
    storePreferences({plugins:[...preferences.plugins,{name:data.name,steps:data.steps}]});
    upload.value=""; draw();
  });
  const composer=document.createElement("details"),title=document.createElement("summary");
  title.textContent="从最近的计算创建插件";
  composer.append(title);
  const recent=records.filter(({item})=>allowed.includes(item.name) && item.args).reverse();
  if (!recent.length) composer.append("完成一次分析后，可在这里选取步骤。");
  else {
    const name=document.createElement("input");
    name.placeholder="插件名称";
    const steps=recent.map(({item,time})=>{
      const box=document.createElement("input"),label=document.createElement("label");
      box.type="checkbox";
      label.append(box,time+"　"+(item.args.kind || item.name)+"　"+JSON.stringify(item.args));
      composer.append(bar(label));
      return {box,tool:item.name,args:item.args};
    });
    composer.append(bar(name,control("创建插件",notice(error,()=>{
      const selected=steps.filter(s=>s.box.checked).map(({tool,args})=>({tool,args}));
      const title=name.value.trim();
      if (!title || !selected.length) throw Error("请填写名称并选择计算步骤。");
      if ([...builtInPlugins,...preferences.plugins].some(p=>p.name===title)) throw Error("已存在同名插件。");
      storePreferences({plugins:[...preferences.plugins,{name:title,steps:selected}]});
      draw(); composer.open=false;
    }))));
  }
  panel.append(list,composer,bar("安装插件",upload),"可用工具　"+allowed.join(" · "));
  draw();
}
async function runPlugin(plugin) {
  const input=read(), results=[];
  const panel=info(plugin.name);
  const msg=document.createElement("p");
  panel.append(msg);
  try {
    for (const step of plugin.steps) {
      if (!$("workspaceInfo").open || !msg.isConnected) return;
      msg.textContent="计算中 · "+step.tool;
      const data=await request("tool/"+step.tool,{lens:input,args:step.args});
      if (!$("workspaceInfo").open || !msg.isConnected) return;
      if (data.note) panel.append(document.createElement("br"),data.note);
      if(step.tool==="spot_matrix") drawSpotMatrix(data,panel);
      if(data.kind==="field_map") drawFieldMap(panel,data);
      for (const curve of data.curves ?? []) chart(curve.title,curve.x,curve.series,panel);
      const detail=document.createElement("details"), title=document.createElement("summary"), pre=document.createElement("pre");
      title.textContent=step.args.kind || step.tool;
      pre.textContent=JSON.stringify(data,null,2);
      detail.append(title,pre);
      panel.append(detail);
      results.push({...step,data});
    }
    if (!msg.isConnected) return;
    const item={name:plugin.name,lens:input,result:results};
    archive(item);
    msg.textContent="已完成 "+results.length+" 项计算 · "+input.name;
    panel.append(control("下载完整数据",()=>download(item,item.name)));
  } catch (e) {msg.textContent=e.message; msg.className="error";}
}

function versionDialog() {
  const panel=info("版本管理");
  const items=JSON.parse(localStorage.getItem("optic.versions") || "[]");
  const note=document.createElement("input"), list=document.createElement("div"), error=document.createElement("p");
  note.placeholder="版本说明"; note.maxLength=100; error.className="error";
  const persist=next=>{
    localStorage.setItem("optic.versions",JSON.stringify(next));
    items.splice(0,items.length,...next); draw();
  };
  const save=control("保存当前版本",notice(error,async()=>{
    const data=await captureProject();
    persist([{data,time:new Date().toISOString(),note:note.value},...items]);
    note.value="";
  }));
  save.className="primary";
  panel.append(bar(note,save),error,list);
  function draw() {
    list.replaceChildren();
    if (!items.length) list.append("尚未保存版本。版本仅存于此浏览器，重要版本请导出。");
    for (const item of items) {
      const {data,time,note}=item;
      const block=document.createElement("section"), diff=document.createElement("div");
      block.className="version";
      const compare=control("比较",notice(error,async()=>{
        if (diff.childElementCount) return diff.replaceChildren();
        const now=await captureProject(), table=document.createElement("table");
        table.innerHTML="<thead><tr><th>参数</th><th>当前</th><th>此版本</th></tr></thead>";
        function visit(a,b,path) {
          if (JSON.stringify(a)===JSON.stringify(b)) return;
          if (a && b && typeof a==="object" && typeof b==="object") {
            for (const k of new Set([...Object.keys(a),...Object.keys(b)]))
              visit(a[k],b[k],path+(Array.isArray(a)?" "+(Number(k)+1):" "+k));
          } else {
            const row=table.insertRow();
            for (const val of [path,JSON.stringify(a)??"—",JSON.stringify(b)??"—"]) row.insertCell().textContent=val;
          }
        }
        visit(now,data,"工程");
        if (table.rows.length===1) table.insertRow().insertCell().textContent="无差异";
        diff.append(table);
      }));
      const restore=control("恢复",notice(error,async()=>{
        const restored=await request("project",data);
        if (!confirm("恢复此版本会替换当前编辑内容和对话。继续？")) return;
        restoreProject(restored);
        $("workspaceInfo").close();
      }));
      const remove=control("删除",notice(error,()=>{
        if (confirm("删除此本地版本？")) persist(items.filter(v=>v!==item));
      }));
      block.append(data.lens.name+"　"+new Date(time).toLocaleString()+"　"+note,
        bar(compare,restore,control("导出",()=>download(data,data.lens.name+".optic")),remove),diff);
      list.append(block);
    }
  }
  draw();
}
