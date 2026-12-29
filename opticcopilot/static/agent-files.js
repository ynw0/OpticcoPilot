"use strict";

// 原文件只在待发送阶段保留。工程和历史复用本机解析后的可见内容。
const attachmentDrafts=new WeakMap();
function draftFiles(session=conversation){
  if(!attachmentDrafts.has(session))attachmentDrafts.set(session,[]);
  return attachmentDrafts.get(session);
}
function readyAttachments(){
  return draftFiles().map(item=>{
    if(item.error)throw Error(item.file.name+" · "+item.error);
    if(!item.data)throw Error("请等待附件解析完成。");
    return item.onlyText?{...item.data,images:[]}:item.data;
  });
}
function attachAgain(files=[]){
  for(const data of files)draftFiles().push({data});
  renderAttachments();
  $("args").focus();
}
function fileSummary(file){
  return [file.name,file.text&&file.text.length.toLocaleString()+" 字",file.images.length&&file.images.length+" 张图"].filter(Boolean).join(" · ");
}
function previewAttachment(data,draft){
  const panel=info(data.name);
  panel.classList.add("attachmentPreview");
  const actions=bar(fileSummary(data));
  if(!draft)actions.append(control("重新附上",()=>{
    $("workspaceInfo").close();attachAgain([data]);
  }));
  if(draft?.file&&/\.pdf$/i.test(data.name))actions.append(control(draft.visual?"仅扫描页附图":"逐页附图",()=>{
    $("workspaceInfo").close();readAgentFile(draft,conversation,!draft.visual);
  }));
  if(draft&&data.images.length&&data.text)actions.append(control(draft.onlyText?"同时发送图片":"仅发送文字",()=>{
    draft.onlyText=!draft.onlyText;renderAttachments();$("workspaceInfo").close();
  }));
  if(data.text)actions.append(control("复制文字",()=>copyWorkbenchText(data.text,"复制附件文字")));
  panel.append(actions);
  if(data.images.length)panel.append(reportElement("p","发送图片需要支持视觉输入的模型。"));
  if(/\.(xlsx?|xls[mb]|ods)$/i.test(data.name))panel.append(reportElement("p","读取工作簿保存的单元格值，不重新计算公式。请先在表格软件中重算并保存。"));
  if(data.text)panel.append(reportElement("pre",data.text));
  for(const pic of data.images){
    const img=document.createElement("img");
    img.alt=pic.label;img.src=pic.url;img.loading="lazy";
    panel.append(reportElement("p",pic.label),img);
  }
}
function attachmentButton(data,draft){
  const button=control(data.name+(draft?.onlyText?" · 仅文字":""),()=>previewAttachment(data,draft));
  button.title=fileSummary(data);button.className="attachmentName";
  if(data.images.length){
    const img=document.createElement("img");
    img.alt="";img.src=data.images[0].url;img.loading="lazy";
    button.prepend(img);
  }
  return button;
}
function renderAttachments(){
  const tray=$("attachmentTray");
  tray.replaceChildren();
  const entries=draftFiles();
  for(const item of entries){
    const chip=document.createElement("div");
    chip.className="attachmentChip";
    const open=item.data?attachmentButton(item.data,item):
      reportElement("span",item.file.name+" · "+(item.error||"解析中…"));
    if(item.error){open.title=item.error;chip.classList.add("error");}
    const remove=control("×",()=>{
      entries.splice(entries.indexOf(item),1);renderAttachments();
    });
    remove.setAttribute("aria-label","移除 "+(item.data?.name??item.file.name));
    chip.append(open,remove);tray.append(chip);
  }
  tray.hidden=!entries.length;
}
async function readAgentFile(item,session,visual=false){
  const file=item.file;
  item.visual=visual;item.onlyText=false;item.data=null;item.error="";
  if(session===conversation)renderAttachments();
  try{
    if(file.size>32*1024*1024)throw Error("单个附件不能超过 32 MiB。");
    const type=file.type.match(/^image\/(png|jpeg|webp|bmp|gif|tiff)$/);
    const filename=type&&!file.name.includes(".")?(file.name||"粘贴图片")+"."+type[1]:file.name;
    const params=new URLSearchParams({filename,visual});
    item.data=await request("agent/attachment?"+params,file);
  }catch(e){
    item.error=e.message;
    if(session===conversation&&draftFiles().includes(item))status(file.name+" · "+e.message,true);
  }
  if(session===conversation)renderAttachments();
}
function addAgentFiles(files){
  const session=conversation,entries=draftFiles(session);
  for(const file of files){
    const item={file};
    entries.push(item);
    readAgentFile(item,session);
  }
}
function setupAgentFiles(){
  const pick=$("agentFiles"),box=$("args"),area=box.closest(".agentComposer");
  $("attachFile").onclick=()=>pick.click();
  pick.onchange=()=>{addAgentFiles([...pick.files]);pick.value="";box.focus();};
  box.addEventListener("paste",e=>{
    if(!chatModes.includes($("mode").value))return;
    const clipboard=e.clipboardData,text=clipboard.getData("text/plain");
    const table=text.includes("\t")&&(/[\n\r]/.test(text)||/<table\b/i.test(clipboard.getData("text/html")));
    const files=[...clipboard.files];
    if(table||(!files.length&&(text.length>2000||text.split(/\r\n?|\n/).length>30))){
      e.preventDefault();
      addAgentFiles([new File([text],table?"粘贴表格.tsv":"粘贴文本.txt",{type:"text/plain"})]);
    }else if(files.length){
      e.preventDefault();addAgentFiles(files);
    }
  });
  area.addEventListener("dragover",e=>{
    if(!chatModes.includes($("mode").value)||!e.dataTransfer.types.includes("Files"))return;
    e.preventDefault();area.classList.add("fileDrop");
  });
  area.addEventListener("dragleave",e=>{if(!area.contains(e.relatedTarget))area.classList.remove("fileDrop");});
  area.addEventListener("drop",e=>{
    area.classList.remove("fileDrop");
    if(!chatModes.includes($("mode").value)||!e.dataTransfer.files.length)return;
    e.preventDefault();addAgentFiles(e.dataTransfer.files);box.focus();
  });
}
