"use strict";

function mcpSelection(){
  return Object.fromEntries(preferences.mcpServers.filter(s=>s.enabled&&s.tools.length)
    .map(s=>[s.name,s.tools.map(t=>t.id)]));
}

async function mcpSettings(form,error){
  const catalog=await request("agent/mcp").catch(e=>{error.textContent=e.message;});
  if(!form.isConnected)return;
  const servers=new Map((catalog?.servers??[]).map(s=>[s.name,s]));
  const draft=new Map(preferences.mcpServers.map(s=>[s.name,structuredClone(s)]));
  const description=reportElement("p","发现会连接所选服务。勾选并启用后，设计对话会加载工具说明，实际调用前逐次确认参数。只读规划和锁定方案不连接。");
  form.append(description);
  if(catalog&&!catalog.installed)form.append(reportElement("p",'请在工作台环境安装 MCP 扩展 · python -m pip install -e ".[mcp]"'));
  const help=expandable("配置服务 · mcp.json",()=>[
    "在运行工作台的主机上保存 ~/.opticcopilot/mcp.json，也可用 OPTICCOPILOT_MCP_CONFIG 指定文件。",
    "本机示例使用项目已有的 MCP 服务。command 可替换为受信任的服务程序绝对路径。凭据只在主机配置。",
    JSON.stringify({mcpServers:{optics:{command:"opticcopilot-mcp",args:[]}}},null,2),
  ].join("\n\n"));
  help.open=!servers.size;
  if(help.open)help.ontoggle();
  form.append(help);
  for(const name of new Set([...servers.keys(),...draft.keys()])){
    const server=servers.get(name);
    const state=draft.get(name)??{name,enabled:false,tools:[]};
    draft.set(name,state);
    const group=document.createElement("fieldset"),legend=reportElement("legend",name+" · "+(server?.transport??"未配置"));
    group.className="mcpGroup";
    const enabled=document.createElement("input"),toggle=document.createElement("label");
    enabled.type="checkbox";enabled.checked=state.enabled;
    enabled.onchange=()=>{state.enabled=enabled.checked;};
    toggle.append(enabled," 启用");
    const search=document.createElement("input"),list=document.createElement("div"),count=document.createElement("output");
    search.type="search";search.placeholder="搜索工具";
    const info=reportElement("small",""),selected=new Map(state.tools.map(item=>[item.id,item]));
    let items=state.tools,discovered=false;
    function update(){
      state.tools=[...selected.values()];
      count.textContent="已选 "+selected.size+(discovered?" / "+items.length:"");
    }
    function matches(){
      const query=search.value.trim().toLowerCase();
      return items.filter(item=>(item.name+" "+(item.description??"")).toLowerCase().includes(query));
    }
    function choose(item,on){
      if(on)selected.set(item.id,{id:item.id,name:item.name});
      else selected.delete(item.id);
      update();
    }
    function draw(){
      list.replaceChildren();
      list.className="mcpList";
      for(const item of matches()){
        const row=document.createElement("div"),box=document.createElement("input");
        box.type="checkbox";box.checked=selected.has(item.id);box.setAttribute("aria-label","授权 "+item.name);
        box.onchange=()=>choose(item,box.checked);
        const body=item.parameters?expandable(item.name,()=>item.description+"\n\n"+JSON.stringify(item.parameters,null,2)):
          reportElement("span",item.name);
        row.append(box,body);list.append(row);
      }
      search.hidden=!items.length;
      update();
    }
    const discover=control("发现工具",async()=>{
      discover.disabled=true;info.textContent="连接中…";
      try{
        items=await request("agent/mcp/discover",{server:name});
        discovered=true;
        const current=new Set(items.map(item=>item.id));
        const lost=[...selected.keys()].filter(id=>!current.has(id));
        for(const id of lost)selected.delete(id);
        info.textContent=lost.length?lost.length+" 项旧授权已失效，请核对变更后的定义。":"目录已更新，新工具需勾选后保存。";
        discover.textContent="刷新目录";draw();
      }catch(e){info.textContent=e.message;}
      finally{discover.disabled=false;}
    });
    discover.disabled=!server||!catalog.installed;
    search.oninput=draw;
    group.append(legend,bar(toggle,discover,search,count,control("清空授权",()=>{selected.clear();draw();})),info,list);
    form.append(group);draw();
  }
  return ()=>{
    const mcpServers=[...draft.values()].filter(s=>s.tools.length);
    storePreferences({mcpServers});
  };
}

function mcpFileView(number,item){
  const type=item.mime??"application/octet-stream";
  const ext=({"image/png":"png","image/jpeg":"jpg","image/webp":"webp","application/pdf":"pdf",
    "text/csv":"csv","text/plain":"txt","application/json":"json","audio/wav":"wav","audio/mpeg":"mp3"})[type]??"bin";
  const name="MCP-"+number+"-"+item.number+"."+ext;
  const file=()=>new File([Uint8Array.from(atob(item.data),c=>c.charCodeAt(0))],name,{type});
  const row=bar(name+" · "+item.bytes.toLocaleString()+" B",control("下载",()=>saveBlob(file(),name)));
  if(["png","jpg","webp"].includes(ext)){
    const img=document.createElement("img");
    img.alt=name;img.loading="lazy";img.src="data:"+type+";base64,"+item.data;
    img.style.maxWidth="100%";row.prepend(img);
  }
  if(!["bin","wav","mp3"].includes(ext))row.append(control("附到输入框",()=>{
    if(!chatModes.includes($("mode").value))selectMode("agent");
    addAgentFiles([file()]);$("args").focus();
  }));
  return row;
}

function confirmMcp(detail,call){
  const panel=info("澄光申请调用外部工具"),error=reportElement("p","");
  error.className="error";
  async function decide(allow){
    approve.disabled=reject.disabled=true;
    try{
      await request("jobs/"+detail.id+"/mcp",{ticket:call.ticket,allow});
      $("workspaceInfo").close();
    }finally{approve.disabled=reject.disabled=false;}
  }
  const approve=control("允许本次调用",notice(error,()=>decide(true)));
  const reject=control("拒绝",notice(error,()=>decide(false)));
  panel.append(reportElement("strong",call.server+" / "+call.tool+" · "+call.transport),
    reportElement("p","以下参数将发送给外部服务。请检查是否包含敏感数据，确认工具可能产生的写入或其他操作。"),
    reportElement("pre",JSON.stringify(call.arguments,null,2)),
    reportElement("p","文字与结构化结果会交给 "+detail.modelTarget+"，二进制文件留在工作台。"),
    bar(approve,reject),error);
}
