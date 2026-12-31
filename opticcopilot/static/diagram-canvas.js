"use strict";

// Offline Mermaid parser & interactive SVG node-graph canvas (zero external dependencies).
const DIAGRAM_TEMPLATES=[
  {
    id:"design_loop",
    name:"光学设计闭环流程",
    code:`flowchart TD
  A([指标定义 · EFL / F# / FOV]) --> B[选择初始结构]
  B --> C[光线追迹与像差分析]
  C --> D{像质是否达标?}
  D -- 否 --> E[构建评价函数与变量]
  E --> F[阻尼最小二乘 / Hammer 优化]
  F --> C
  D -- 是 --> G[公差分析与蒙特卡洛]
  G --> H{良率满足量产?}
  H -- 否 --> E
  H -- 是 --> I([输出加工图与玻璃表])`
  },
  {
    id:"lens_pipeline",
    name:"双引擎分析管线",
    code:`flowchart LR
  L[镜头处方 LDE] --> S{分析引擎}
  subgraph 计算后端
    S -->|原生| O[Optiland 引擎]
    S -->|原生副本| Z[Zemax ZOS-API]
  end
  O --> R[MTF / 波前 / 点列图]
  Z --> R
  R --> I([图像模拟与星光夜视评估])`
  },
  {
    id:"zos_sequence",
    name:"双引擎调用时序",
    code:`sequenceDiagram
  participant U as 设计界面
  participant B as OpticcoPilot 后端
  participant O as Optiland
  participant Z as OpticStudio
  U->>B: 发起分析请求 (MTF / OPD)
  B->>O: 实时光线追迹计算
  O-->>B: 返回原生分析数据
  B->>Z: 同步处方并调用 ZOS-API
  Z-->>B: 返回 Zemax 复算结果
  B-->>U: 双引擎并排对比渲染`
  },
  {
    id:"opt_state",
    name:"优化状态流转",
    code:`stateDiagram-v2
  [*] --> 待基线复核
  待基线复核 --> 优化迭代中 : 启动优化
  优化迭代中 --> 候选待审阅 : 达到收敛
  候选待审阅 --> 优化迭代中 : 调整权重继续
  候选待审阅 --> 已采纳方案 : 确认替换镜头
  已采纳方案 --> [*]`
  }
];

function stripOuterQuotes(s){
  const t=String(s||"").trim();
  if((t.startsWith('"')&&t.endsWith('"'))||(t.startsWith("'")&&t.endsWith("'")))return t.slice(1,-1);
  return t;
}

function cleanMermaidLabel(raw){
  return stripOuterQuotes(raw).replace(/<br\s*\/?>/gi,"\n").replace(/\\n/g,"\n").trim();
}

function parseNodeToken(token){
  let t=String(token||"").trim();
  if(!t)return null;
  let className="";
  const clsMatch=t.match(/:::([A-Za-z0-9_-]+)$/);
  if(clsMatch){className=clsMatch[1];t=t.slice(0,clsMatch.index).trim();}

  const patterns=[
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\(\[([\s\S]+?)\]\)$/,"stadium"],
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\[\(([\s\S]+?)\)\]$/,"database"],
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\(\(([\s\S]+?)\)\)$/,"circle"],
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\[\[([\s\S]+?)\]\]$/,"subroutine"],
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\{\{([\s\S]+?)\}\}$/,"hexagon"],
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\{([\s\S]+?)\}$/,"diamond"],
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\(([\s\S]+?)\)$/,"rounded"],
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\[([\s\S]+?)\]$/,"rect"],
    [/^([A-Za-z0-9_\u4e00-\u9fff.-]+)$/,"bare"]
  ];
  for(const [re,shape] of patterns){
    const m=t.match(re);
    if(m){
      const id=m[1];
      const label=shape==="bare"?id:cleanMermaidLabel(m[2]);
      return {id,label,shape,className};
    }
  }
  return null;
}

function parseStyleProps(str){
  const out={};
  for(const part of String(str||"").split(",")){
    const idx=part.indexOf(":");
    if(idx<0)continue;
    const k=part.slice(0,idx).trim().toLowerCase();
    const v=part.slice(idx+1).trim();
    if(k&&v)out[k]=v;
  }
  return out;
}

// Split a flowchart edge statement into segments of node-groups and edge connectors.
function splitFlowchartChain(line){
  const connectors=[
    {re:/<-->\|([^|]*)\|/,style:"solid",arrow:"both"},
    {re:/-->\|([^|]*)\|/,style:"solid",arrow:"end"},
    {re:/--->\|([^|]*)\|/,style:"solid",arrow:"end"},
    {re:/-\.->\|([^|]*)\|/,style:"dashed",arrow:"end"},
    {re:/==>\|([^|]*)\|/,style:"thick",arrow:"end"},
    {re:/---\|([^|]*)\|/,style:"solid",arrow:"none"},
    {re:/--\s+([^-\n]+?)\s+-->/,style:"solid",arrow:"end"},
    {re:/--\s+([^-\n]+?)\s+---/,style:"solid",arrow:"none"},
    {re:/-\.\s+([^.\n]+?)\s+\.->/,style:"dashed",arrow:"end"},
    {re:/==\s+([^=\n]+?)\s+==>/,style:"thick",arrow:"end"},
    {re:/<-->/,style:"solid",arrow:"both"},
    {re:/-\.->/,style:"dashed",arrow:"end"},
    {re:/==>/,style:"thick",arrow:"end"},
    {re:/--->/,style:"solid",arrow:"end"},
    {re:/-->/,style:"solid",arrow:"end"},
    {re:/-\.-/,style:"dashed",arrow:"none"},
    {re:/===/,style:"thick",arrow:"none"},
    {re:/---/,style:"solid",arrow:"none"}
  ];

  // Walk outside brackets/quotes to find the earliest connector match.
  const segments=[];
  let rest=line;
  while(rest.length){
    let best=null;
    let depth=0,quote=null;
    for(let i=0;i<rest.length;i++){
      const ch=rest[i];
      if(quote){if(ch===quote&&rest[i-1]!=="\\")quote=null;continue;}
      if(ch==='"'||ch==="'"){quote=ch;continue;}
      if(ch==="["||ch==="("||ch==="{"){depth++;continue;}
      if(ch==="]"||ch===")"||ch==="}"){if(depth>0)depth--;continue;}
      if(depth>0)continue;
      const slice=rest.slice(i);
      for(const c of connectors){
        const m=slice.match(c.re);
        if(m&&m.index===0){
          best={idx:i,len:m[0].length,label:m[1]?cleanMermaidLabel(m[1]):"",style:c.style,arrow:c.arrow};
          break;
        }
      }
      if(best)break;
    }
    if(!best){
      segments.push({kind:"nodes",text:rest.trim()});
      break;
    }
    segments.push({kind:"nodes",text:rest.slice(0,best.idx).trim()});
    segments.push({kind:"edge",label:best.label,style:best.style,arrow:best.arrow});
    rest=rest.slice(best.idx+best.len);
  }
  return segments;
}

function splitAmpersandNodes(text){
  const parts=[];
  let cur="",depth=0,quote=null;
  for(let i=0;i<text.length;i++){
    const ch=text[i];
    if(quote){cur+=ch;if(ch===quote&&text[i-1]!=="\\")quote=null;continue;}
    if(ch==='"'||ch==="'"){quote=ch;cur+=ch;continue;}
    if(ch==="["||ch==="("||ch==="{"){depth++;cur+=ch;continue;}
    if(ch==="]"||ch===")"||ch==="}"){if(depth>0)depth--;cur+=ch;continue;}
    if(ch==="&"&&depth===0){parts.push(cur.trim());cur="";continue;}
    cur+=ch;
  }
  if(cur.trim())parts.push(cur.trim());
  return parts;
}

function parseFlowchart(lines,dir){
  const nodes=new Map();
  const edges=[];
  const subgraphs=[];
  const sgStack=[];
  const classDefs=new Map();
  const nodeStyles=new Map();

  function ensureNode(tok){
    if(!tok)return null;
    const prev=nodes.get(tok.id);
    const sgId=sgStack.length?sgStack[sgStack.length-1].id:null;
    if(!prev){
      const item={id:tok.id,label:tok.label||tok.id,shape:tok.shape==="bare"?"rect":tok.shape,subgraph:sgId,className:tok.className||""};
      nodes.set(tok.id,item);
      return item;
    }
    if(tok.shape!=="bare"){prev.shape=tok.shape;prev.label=tok.label;}
    if(tok.className)prev.className=tok.className;
    if(sgId&&!prev.subgraph)prev.subgraph=sgId;
    return prev;
  }

  for(const raw of lines){
    const line=raw.trim();
    if(!line||line.startsWith("%%"))continue;
    if(/^direction\s+(TD|TB|BT|LR|RL)\b/i.test(line)){
      if(!sgStack.length)dir=line.match(/^direction\s+(TD|TB|BT|LR|RL)/i)[1].toUpperCase();
      continue;
    }
    const sgMatch=line.match(/^subgraph\s+(.+)$/i);
    if(sgMatch){
      const spec=sgMatch[1].trim();
      const idTitle=spec.match(/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*\[(.+)\]$/);
      const id=idTitle?idTitle[1]:("sg_"+(subgraphs.length+1));
      const title=cleanMermaidLabel(idTitle?idTitle[2]:spec);
      const sg={id,title};
      subgraphs.push(sg);
      sgStack.push(sg);
      continue;
    }
    if(/^end$/i.test(line)){if(sgStack.length)sgStack.pop();continue;}
    const cdMatch=line.match(/^classDef\s+([A-Za-z0-9_-]+)\s+(.+)$/i);
    if(cdMatch){classDefs.set(cdMatch[1],parseStyleProps(cdMatch[2]));continue;}
    const clsAssign=line.match(/^class\s+([A-Za-z0-9_,\s-]+)\s+([A-Za-z0-9_-]+)$/i);
    if(clsAssign){
      for(const id of clsAssign[1].split(",").map(s=>s.trim()).filter(Boolean)){
        const n=nodes.get(id);
        if(n)n.className=clsAssign[2];
      }
      continue;
    }
    const stMatch=line.match(/^style\s+([A-Za-z0-9_\u4e00-\u9fff.-]+)\s+(.+)$/i);
    if(stMatch){nodeStyles.set(stMatch[1],parseStyleProps(stMatch[2]));continue;}
    if(/^linkStyle\b|^click\b/i.test(line))continue;

    const segs=splitFlowchartChain(line);
    if(segs.length===1&&segs[0].kind==="nodes"){
      for(const part of splitAmpersandNodes(segs[0].text)){
        ensureNode(parseNodeToken(part));
      }
      continue;
    }
    for(let i=0;i+2<segs.length;i+=2){
      const leftList=splitAmpersandNodes(segs[i].text).map(parseNodeToken).filter(Boolean).map(ensureNode);
      const edge=segs[i+1];
      const rightList=splitAmpersandNodes(segs[i+2].text).map(parseNodeToken).filter(Boolean).map(ensureNode);
      for(const a of leftList){
        for(const b of rightList){
          if(a&&b)edges.push({from:a.id,to:b.id,label:edge.label,style:edge.style,arrow:edge.arrow});
        }
      }
    }
  }

  for(const n of nodes.values()){
    const fromClass=n.className&&classDefs.has(n.className)?classDefs.get(n.className):{};
    const direct=nodeStyles.get(n.id)||{};
    n.style={...fromClass,...direct};
  }
  return {type:"flowchart",dir:dir==="TB"?"TD":dir,nodes:[...nodes.values()],edges,subgraphs};
}

function parseStateDiagram(lines){
  let dir="TD";
  const nodes=new Map();
  const edges=[];
  let startCount=0,endCount=0;

  function ensureState(id,label,shape){
    const existing=nodes.get(id);
    if(!existing){
      const item={id,label:label||id,shape:shape||"rounded",subgraph:null,style:{}};
      nodes.set(id,item);
      return item;
    }
    if(label&&label!==id)existing.label=label;
    return existing;
  }

  for(const raw of lines){
    const line=raw.trim();
    if(!line||line.startsWith("%%"))continue;
    const d=line.match(/^direction\s+(TD|TB|BT|LR|RL)/i);
    if(d){dir=d[1].toUpperCase();continue;}
    const alias=line.match(/^state\s+"([^"]+)"\s+as\s+([A-Za-z0-9_\u4e00-\u9fff.-]+)$/i);
    if(alias){ensureState(alias[2],cleanMermaidLabel(alias[1]),"rounded");continue;}
    const trans=line.match(/^(\[\*\]|[A-Za-z0-9_\u4e00-\u9fff.-]+)\s*-->\s*(\[\*\]|[A-Za-z0-9_\u4e00-\u9fff.-]+)(?:\s*:\s*(.+))?$/);
    if(trans){
      let fromId=trans[1],toId=trans[2];
      if(fromId==="[*]"){
        fromId="__start_"+(++startCount);
        ensureState(fromId,"开始","circle");
      }else ensureState(fromId,fromId,"rounded");
      if(toId==="[*]"){
        toId="__end_"+(++endCount);
        ensureState(toId,"结束","circle");
      }else ensureState(toId,toId,"rounded");
      edges.push({from:fromId,to:toId,label:trans[3]?cleanMermaidLabel(trans[3]):"",style:"solid",arrow:"end"});
    }
  }
  return {type:"state",dir:dir==="TB"?"TD":dir,nodes:[...nodes.values()],edges,subgraphs:[]};
}

function parseSequenceDiagram(lines){
  const participants=[];
  const pMap=new Map();
  const messages=[];

  function ensureParticipant(id,label,kind){
    if(!pMap.has(id)){
      const p={id,label:label||id,kind:kind||"participant"};
      pMap.set(id,p);
      participants.push(p);
    }else if(label&&label!==id){
      pMap.get(id).label=label;
    }
    return pMap.get(id);
  }

  for(const raw of lines){
    const line=raw.trim();
    if(!line||line.startsWith("%%"))continue;
    const pm=line.match(/^(participant|actor)\s+([A-Za-z0-9_\u4e00-\u9fff.-]+)(?:\s+as\s+(.+))?$/i);
    if(pm){ensureParticipant(pm[2],pm[3]?cleanMermaidLabel(pm[3]):pm[2],pm[1].toLowerCase());continue;}
    const mm=line.match(/^([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*(-->>|->>|-->|->|--x|-x)\s*([A-Za-z0-9_\u4e00-\u9fff.-]+)\s*:\s*(.*)$/);
    if(mm){
      ensureParticipant(mm[1],mm[1],"participant");
      ensureParticipant(mm[3],mm[3],"participant");
      const op=mm[2];
      messages.push({
        from:mm[1],
        to:mm[3],
        label:cleanMermaidLabel(mm[4]),
        dashed:op.startsWith("--"),
        arrow:op.endsWith("x")?"cross":"end"
      });
    }
  }
  return {type:"sequence",participants,messages};
}

function parseMermaidDiagram(source){
  const rawLines=String(source||"").replace(/\r\n?/g,"\n").split("\n");
  // Split semicolon-separated statements on single lines for flowchart convenience.
  const lines=[];
  for(const l of rawLines){
    const t=l.trim();
    if(!t||t.startsWith("%%"))continue;
    lines.push(t);
  }
  if(!lines.length)return {error:"未检测到 Mermaid 内容"};

  const first=lines[0];
  const flowHead=first.match(/^(?:flowchart|graph)(?:\s+(TD|TB|BT|LR|RL))?\b/i);
  if(flowHead){
    const dir=(flowHead[1]||"TD").toUpperCase();
    const parsed=parseFlowchart(lines.slice(1),dir);
    if(!parsed.nodes.length)return {error:"未解析到任何节点，请检查流程图语法（如 A[起点] --> B[终点]）。"};
    return parsed;
  }
  if(/^stateDiagram(?:-v2)?\b/i.test(first)){
    const parsed=parseStateDiagram(lines.slice(1));
    if(!parsed.nodes.length)return {error:"未解析到状态节点，请检查 stateDiagram 语法。"};
    return parsed;
  }
  if(/^sequenceDiagram\b/i.test(first)){
    const parsed=parseSequenceDiagram(lines.slice(1));
    if(!parsed.participants.length)return {error:"未解析到参与者或消息，请检查 sequenceDiagram 语法。"};
    return parsed;
  }
  // Fallback: if lines contain arrows like -->, parse as flowchart TD.
  if(lines.some(l=>/-->|==>|-\.->|---/.test(l))){
    const parsed=parseFlowchart(lines,"TD");
    if(parsed.nodes.length)return parsed;
  }
  return {error:"暂不支持该 Mermaid 类型，目前支持 flowchart / graph、sequenceDiagram 与 stateDiagram-v2。"};
}

// Measure approximate text box size (works identically in browser & Node without DOM measurement).
function measureLabel(text,fontSize=13){
  const lines=String(text||"").split("\n");
  let maxW=0;
  for(const line of lines){
    let w=0;
    for(const ch of line){
      w+=/[\u2e80-\u9fff\uff00-\uffef]/.test(ch)?fontSize*1.04:fontSize*0.62;
    }
    if(w>maxW)maxW=w;
  }
  return {lines,width:Math.max(44,Math.ceil(maxW)),height:Math.max(18,lines.length*Math.round(fontSize*1.38))};
}

function layoutFlowchart(parsed){
  const nodes=parsed.nodes.map(n=>{
    const m=measureLabel(n.label,13);
    let w=Math.max(96,m.width+32);
    let h=Math.max(42,m.height+22);
    if(n.shape==="diamond"){w=Math.max(116,Math.round(m.width*1.35)+44);h=Math.max(66,Math.round(m.height*1.45)+32);}
    else if(n.shape==="circle"){const d=Math.max(54,Math.max(m.width,m.height)+26);w=d;h=d;}
    else if(n.shape==="database"){h=Math.max(52,m.height+30);}
    return {...n,lines:m.lines,w,h,x:0,y:0};
  });
  const byId=new Map(nodes.map(n=>[n.id,n]));
  const adj=new Map(nodes.map(n=>[n.id,[]]));
  const indeg=new Map(nodes.map(n=>[n.id,0]));
  for(const e of parsed.edges){
    if(!byId.has(e.from)||!byId.has(e.to)||e.from===e.to)continue;
    adj.get(e.from).push(e.to);
    indeg.set(e.to,indeg.get(e.to)+1);
  }

  // Cycle-tolerant longest-path layering: identify back-edges via DFS first, then relax DAG edges.
  const state=new Map(); // 0=unvisited, 1=visiting, 2=done
  const dagEdges=[];
  const roots=nodes.filter(n=>indeg.get(n.id)===0).map(n=>n.id);
  const startOrder=[...roots,...nodes.map(n=>n.id)];
  function dfs(u){
    state.set(u,1);
    for(const v of adj.get(u)){
      const st=state.get(v)||0;
      if(st===1)continue; // back-edge in cycle
      dagEdges.push([u,v]);
      if(st===0)dfs(v);
    }
    state.set(u,2);
  }
  for(const id of startOrder){if(!state.get(id))dfs(id);}

  const layer=new Map(nodes.map(n=>[n.id,0]));
  for(let iter=0;iter<nodes.length;iter++){
    let changed=false;
    for(const [u,v] of dagEdges){
      const nextL=(layer.get(u)||0)+1;
      if(nextL>(layer.get(v)||0)){layer.set(v,nextL);changed=true;}
    }
    if(!changed)break;
  }

  const maxLayer=Math.max(0,...layer.values());
  const layers=Array.from({length:maxLayer+1},()=>[]);
  for(const n of nodes)layers[layer.get(n.id)].push(n);

  // Barycenter ordering to reduce crossings.
  const revAdj=new Map(nodes.map(n=>[n.id,[]]));
  for(const e of parsed.edges){
    if(byId.has(e.from)&&byId.has(e.to)&&e.from!==e.to)revAdj.get(e.to).push(e.from);
  }
  for(let pass=0;pass<2;pass++){
    for(let l=1;l<layers.length;l++){
      const prevIdx=new Map(layers[l-1].map((n,i)=>[n.id,i]));
      layers[l].sort((a,b)=>{
        const avg=id=>{
          const ps=revAdj.get(id).filter(p=>prevIdx.has(p));
          return ps.length?ps.reduce((s,p)=>s+prevIdx.get(p),0)/ps.length:999;
        };
        return avg(a.id)-avg(b.id);
      });
    }
  }

  const horizontal=parsed.dir==="LR"||parsed.dir==="RL";
  const reverse=parsed.dir==="BT"||parsed.dir==="RL";
  const orderedLayers=reverse?[...layers].reverse():layers;
  const gapMain=horizontal?76:62;
  const gapCross=horizontal?34:44;
  const pad=36;

  // Compute primary-axis offsets per layer and center each layer along the cross-axis.
  const layerMainSizes=orderedLayers.map(arr=>Math.max(40,...arr.map(n=>horizontal?n.w:n.h)));
  const layerCrossTotals=orderedLayers.map(arr=>arr.reduce((s,n)=>s+(horizontal?n.h:n.w),0)+Math.max(0,arr.length-1)*gapCross);
  const maxCross=Math.max(120,...layerCrossTotals);

  let mainCursor=pad;
  for(let l=0;l<orderedLayers.length;l++){
    const arr=orderedLayers[l];
    const mainSize=layerMainSizes[l];
    let crossCursor=pad+(maxCross-layerCrossTotals[l])/2;
    for(const n of arr){
      if(horizontal){
        n.x=Math.round(mainCursor+(mainSize-n.w)/2);
        n.y=Math.round(crossCursor);
        crossCursor+=n.h+gapCross;
      }else{
        n.x=Math.round(crossCursor);
        n.y=Math.round(mainCursor+(mainSize-n.h)/2);
        crossCursor+=n.w+gapCross;
      }
    }
    mainCursor+=mainSize+gapMain;
  }

  const width=Math.max(320,Math.ceil(Math.max(...nodes.map(n=>n.x+n.w))+pad));
  const height=Math.max(200,Math.ceil(Math.max(...nodes.map(n=>n.y+n.h))+pad));
  return {type:parsed.type,dir:parsed.dir,nodes,edges:parsed.edges,subgraphs:parsed.subgraphs||[],width,height};
}

function layoutSequence(parsed){
  const colW=164,rowH=48,topPad=26,headH=42,sidePad=36;
  const participants=parsed.participants.map((p,i)=>{
    const m=measureLabel(p.label,13);
    const w=Math.max(108,m.width+28);
    return {...p,lines:m.lines,w,h:headH,cx:sidePad+i*colW+colW/2,y:topPad};
  });
  const byId=new Map(participants.map(p=>[p.id,p]));
  const messages=parsed.messages.map((msg,idx)=>{
    const a=byId.get(msg.from),b=byId.get(msg.to);
    return {...msg,fromX:a?a.cx:0,toX:b?b.cx:0,y:topPad+headH+34+idx*rowH};
  });
  const bottomY=topPad+headH+46+Math.max(1,messages.length)*rowH;
  const width=Math.max(340,sidePad*2+participants.length*colW);
  const height=bottomY+30;
  return {type:"sequence",participants,messages,bottomY,width,height};
}

function layoutDiagram(parsed){
  if(parsed.error)return parsed;
  if(parsed.type==="sequence")return layoutSequence(parsed);
  return layoutFlowchart(parsed);
}

// Compute edge anchor point on the boundary of a node toward (tx, ty).
function nodeBoundaryPoint(node,tx,ty){
  const cx=node.x+node.w/2,cy=node.y+node.h/2;
  const dx=tx-cx,dy=ty-cy;
  if(Math.abs(dx)<1e-3&&Math.abs(dy)<1e-3)return {x:cx,y:cy};
  const hw=node.w/2,hh=node.h/2;
  if(node.shape==="circle"){
    const r=Math.min(hw,hh);
    const d=Math.hypot(dx,dy);
    return {x:cx+dx/d*r,y:cy+dy/d*r};
  }
  if(node.shape==="diamond"){
    const denom=Math.abs(dx)/hw+Math.abs(dy)/hh;
    return {x:cx+dx/denom,y:cy+dy/denom};
  }
  const sx=Math.abs(dx)>1e-6?hw/Math.abs(dx):Infinity;
  const sy=Math.abs(dy)>1e-6?hh/Math.abs(dy):Infinity;
  const t=Math.min(sx,sy);
  return {x:cx+dx*t,y:cy+dy*t};
}

function svgEl(tag,attrs={}){
  const el=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [k,v] of Object.entries(attrs))if(v!=null)el.setAttribute(k,String(v));
  return el;
}

function buildNodeShapeSvg(node){
  const g=svgEl("g",{class:"diagramNode","data-id":node.id});
  const fill=node.style?.fill||(node.shape==="diamond"?"#fff7e6":node.shape==="circle"?"#eaf6f1":"#ffffff");
  const stroke=node.style?.stroke||(node.shape==="diamond"?"#d48806":node.shape==="circle"?"#1d8a63":"#3b78b8");
  const color=node.style?.color||"#143352";
  const sw=node.style?.["stroke-width"]||"1.7";

  let shapeEl;
  const {w,h}=node;
  if(node.shape==="diamond"){
    shapeEl=svgEl("polygon",{points:`${w/2},0 ${w},${h/2} ${w/2},${h} 0,${h/2}`,fill,stroke,"stroke-width":sw});
  }else if(node.shape==="circle"){
    shapeEl=svgEl("circle",{cx:w/2,cy:h/2,r:Math.min(w,h)/2,fill,stroke,"stroke-width":sw});
  }else if(node.shape==="stadium"){
    shapeEl=svgEl("rect",{x:0,y:0,width:w,height:h,rx:h/2,ry:h/2,fill,stroke,"stroke-width":sw});
  }else if(node.shape==="rounded"){
    shapeEl=svgEl("rect",{x:0,y:0,width:w,height:h,rx:10,ry:10,fill,stroke,"stroke-width":sw});
  }else if(node.shape==="database"){
    const ry=7;
    shapeEl=svgEl("g");
    shapeEl.append(
      svgEl("path",{d:`M0,${ry} L0,${h-ry} A${w/2},${ry} 0 0,0 ${w},${h-ry} L${w},${ry}`,fill,stroke,"stroke-width":sw}),
      svgEl("ellipse",{cx:w/2,cy:ry,rx:w/2,ry,fill,stroke,"stroke-width":sw})
    );
  }else if(node.shape==="subroutine"){
    shapeEl=svgEl("g");
    shapeEl.append(
      svgEl("rect",{x:0,y:0,width:w,height:h,rx:4,ry:4,fill,stroke,"stroke-width":sw}),
      svgEl("line",{x1:8,y1:0,x2:8,y2:h,stroke,"stroke-width":sw}),
      svgEl("line",{x1:w-8,y1:0,x2:w-8,y2:h,stroke,"stroke-width":sw})
    );
  }else if(node.shape==="hexagon"){
    const dx=14;
    shapeEl=svgEl("polygon",{points:`${dx},0 ${w-dx},0 ${w},${h/2} ${w-dx},${h} ${dx},${h} 0,${h/2}`,fill,stroke,"stroke-width":sw});
  }else{
    shapeEl=svgEl("rect",{x:0,y:0,width:w,height:h,rx:6,ry:6,fill,stroke,"stroke-width":sw});
  }
  g.append(shapeEl);

  const text=svgEl("text",{x:w/2,y:h/2,"text-anchor":"middle","dominant-baseline":"central",fill,style:`fill:${color};font-size:13px;font-weight:500;pointer-events:none;user-select:none`});
  const lines=node.lines||[node.label];
  const lineH=18;
  const startY=h/2-((lines.length-1)*lineH)/2;
  lines.forEach((ln,idx)=>{
    const ts=svgEl("tspan",{x:w/2,y:startY+idx*lineH});
    ts.textContent=ln;
    text.append(ts);
  });
  g.append(text);
  g.setAttribute("transform",`translate(${node.x},${node.y})`);
  return g;
}

function buildEdgePath(fromNode,toNode,dir,idxOffset=0){
  const fc={x:fromNode.x+fromNode.w/2,y:fromNode.y+fromNode.h/2};
  const tc={x:toNode.x+toNode.w/2,y:toNode.y+toNode.h/2};
  const p1=nodeBoundaryPoint(fromNode,tc.x,tc.y);
  const p2=nodeBoundaryPoint(toNode,fc.x,fc.y);
  const dx=p2.x-p1.x,dy=p2.y-p1.y;
  const horiz=dir==="LR"||dir==="RL";
  let d,midX,midY;
  if(Math.abs(idxOffset)>0.1){
    const len=Math.hypot(dx,dy)||1;
    const nx=-dy/len*idxOffset,ny=dx/len*idxOffset;
    const cx=(p1.x+p2.x)/2+nx,cy=(p1.y+p2.y)/2+ny;
    d=`M${p1.x.toFixed(1)},${p1.y.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
    midX=(p1.x+2*cx+p2.x)/4;midY=(p1.y+2*cy+p2.y)/4;
  }else if(horiz&&Math.abs(dy)>8){
    const c1x=p1.x+dx*0.48,c2x=p2.x-dx*0.48;
    d=`M${p1.x.toFixed(1)},${p1.y.toFixed(1)} C${c1x.toFixed(1)},${p1.y.toFixed(1)} ${c2x.toFixed(1)},${p2.y.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
    midX=(p1.x+p2.x)/2;midY=(p1.y+p2.y)/2;
  }else if(!horiz&&Math.abs(dx)>8){
    const c1y=p1.y+dy*0.48,c2y=p2.y-dy*0.48;
    d=`M${p1.x.toFixed(1)},${p1.y.toFixed(1)} C${p1.x.toFixed(1)},${c1y.toFixed(1)} ${p2.x.toFixed(1)},${c2y.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
    midX=(p1.x+p2.x)/2;midY=(p1.y+p2.y)/2;
  }else{
    d=`M${p1.x.toFixed(1)},${p1.y.toFixed(1)} L${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
    midX=(p1.x+p2.x)/2;midY=(p1.y+p2.y)/2;
  }
  return {d,midX,midY};
}

function serializeSvgString(svgNode,layout){
  const clone=svgNode.cloneNode(true);
  clone.setAttribute("xmlns","http://www.w3.org/2000/svg");
  clone.setAttribute("width",String(layout.width));
  clone.setAttribute("height",String(layout.height));
  clone.setAttribute("viewBox",`0 0 ${layout.width} ${layout.height}`);
  const vp=clone.querySelector(".diagramViewport");
  if(vp)vp.setAttribute("transform","translate(0,0) scale(1)");
  const bg=svgEl("rect",{x:0,y:0,width:layout.width,height:layout.height,fill:"#f8fbfe"});
  clone.insertBefore(bg,clone.firstChild);
  return new XMLSerializer().serializeToString(clone);
}

function exportDiagramPng(svgNode,layout,filename){
  const xml=serializeSvgString(svgNode,layout);
  const blob=new Blob([xml],{type:"image/svg+xml;charset=utf-8"});
  const url=URL.createObjectURL(blob);
  const img=new Image();
  img.onload=()=>{
    const scale=2;
    const canvas=document.createElement("canvas");
    canvas.width=Math.ceil(layout.width*scale);
    canvas.height=Math.ceil(layout.height*scale);
    const ctx=canvas.getContext("2d");
    ctx.fillStyle="#f8fbfe";
    ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.scale(scale,scale);
    ctx.drawImage(img,0,0);
    URL.revokeObjectURL(url);
    canvas.toBlob(b=>{if(b&&typeof saveBlob==="function")saveBlob(b,filename);},"image/png");
  };
  img.onerror=()=>URL.revokeObjectURL(url);
  img.src=url;
}

function mountDiagramWidget(container,options={}){
  const compact=Boolean(options.compact);
  let code=String(options.code||"").trim();
  let layout=null;
  let tx=0,ty=0,scale=1;
  let editorVisible=Boolean(options.showEditor);
  const markerId="diagArrow_"+Math.random().toString(36).slice(2,8);

  const root=document.createElement("div");
  root.className=compact?"diagramInlineCard":"diagramCanvasWrap";

  const toolbar=document.createElement("div");
  toolbar.className="diagramToolbar";

  const statusTag=document.createElement("span");
  statusTag.className="diagramMeta";

  const stage=document.createElement("div");
  stage.className="diagramStage";

  const svg=svgEl("svg",{class:"diagramSvg",width:"100%",height:"100%"});
  const defs=svgEl("defs");
  const marker=svgEl("marker",{id:markerId,viewBox:"0 0 10 10",refX:"9",refY:"5",markerWidth:"7",markerHeight:"7",orient:"auto-start-reverse"});
  marker.append(svgEl("path",{d:"M 0 1 L 10 5 L 0 9 z",fill:"#4a6f92"}));
  defs.append(marker);
  svg.append(defs);

  const viewport=svgEl("g",{class:"diagramViewport"});
  svg.append(viewport);
  stage.append(svg);

  const errBox=document.createElement("div");
  errBox.className="diagramError";
  errBox.hidden=true;

  const editorWrap=document.createElement("div");
  editorWrap.className="diagramEditor";
  editorWrap.hidden=!editorVisible;
  const textarea=document.createElement("textarea");
  textarea.spellcheck=false;
  textarea.value=code;
  textarea.setAttribute("aria-label","Mermaid 源码");
  editorWrap.append(textarea);

  const sourcePre=document.createElement("pre");
  sourcePre.className="diagramSourcePre";
  sourcePre.hidden=true;
  sourcePre.textContent=code;

  function applyTransform(){
    viewport.setAttribute("transform",`translate(${tx.toFixed(1)},${ty.toFixed(1)}) scale(${scale.toFixed(3)})`);
  }

  function fitView(){
    if(!layout||layout.error)return;
    const rect=stage.getBoundingClientRect();
    const sw=rect.width||(compact?480:560);
    const sh=rect.height||(compact?260:420);
    const s=Math.min(1.15,(sw-24)/Math.max(1,layout.width),(sh-24)/Math.max(1,layout.height));
    scale=Math.max(0.25,s);
    tx=(sw-layout.width*scale)/2;
    ty=(sh-layout.height*scale)/2;
    applyTransform();
  }

  let edgeRefs=[];
  let sgRefs=[];

  function updateSubgraphs(){
    if(!layout||!sgRefs.length)return;
    for(const item of sgRefs){
      const members=layout.nodes.filter(n=>n.subgraph===item.sg.id);
      if(!members.length){item.group.setAttribute("display","none");continue;}
      item.group.removeAttribute("display");
      const minX=Math.min(...members.map(n=>n.x))-18;
      const minY=Math.min(...members.map(n=>n.y))-30;
      const maxX=Math.max(...members.map(n=>n.x+n.w))+18;
      const maxY=Math.max(...members.map(n=>n.y+n.h))+16;
      item.rect.setAttribute("x",minX);item.rect.setAttribute("y",minY);
      item.rect.setAttribute("width",maxX-minX);item.rect.setAttribute("height",maxY-minY);
      item.label.setAttribute("x",minX+10);item.label.setAttribute("y",minY+17);
    }
  }

  function updateEdges(){
    if(!layout||layout.type==="sequence")return;
    const byId=new Map(layout.nodes.map(n=>[n.id,n]));
    for(const ref of edgeRefs){
      const a=byId.get(ref.edge.from),b=byId.get(ref.edge.to);
      if(!a||!b)continue;
      const geom=buildEdgePath(a,b,layout.dir,ref.offset);
      ref.path.setAttribute("d",geom.d);
      if(ref.labelG){
        ref.labelG.setAttribute("transform",`translate(${geom.midX.toFixed(1)},${geom.midY.toFixed(1)})`);
      }
    }
  }

  function renderDiagram(src,resetLayout=true){
    code=String(src||"").trim();
    sourcePre.textContent=code;
    const parsed=parseMermaidDiagram(code);
    if(parsed.error){
      errBox.textContent=parsed.error;
      errBox.hidden=false;
      statusTag.textContent="语法待修正";
      return;
    }
    errBox.hidden=true;
    const prevPos=new Map();
    if(!resetLayout&&layout&&layout.nodes){
      for(const n of layout.nodes)prevPos.set(n.id,{x:n.x,y:n.y});
    }
    layout=layoutDiagram(parsed);
    if(layout.nodes){
      for(const n of layout.nodes){
        const p=prevPos.get(n.id);
        if(p){n.x=p.x;n.y=p.y;}
      }
    }
    viewport.replaceChildren();
    edgeRefs=[];
    sgRefs=[];

    if(layout.type==="sequence"){
      statusTag.textContent=`时序图 · ${layout.participants.length} 参与者 · ${layout.messages.length} 消息`;
      const lifeG=svgEl("g");
      for(const p of layout.participants){
        lifeG.append(svgEl("line",{x1:p.cx,y1:p.y+p.h,x2:p.cx,y2:layout.bottomY,stroke:"#9bb5cf","stroke-width":"1.5","stroke-dasharray":"5 4"}));
        const box=svgEl("g",{transform:`translate(${p.cx-p.w/2},${p.y})`});
        box.append(svgEl("rect",{width:p.w,height:p.h,rx:8,ry:8,fill:"#eef6ff",stroke:"#3b78b8","stroke-width":"1.6"}));
        const t=svgEl("text",{x:p.w/2,y:p.h/2,"text-anchor":"middle","dominant-baseline":"central",style:"fill:#143352;font-size:13px;font-weight:600"});
        t.textContent=p.label;
        box.append(t);
        lifeG.append(box);
      }
      viewport.append(lifeG);

      const msgG=svgEl("g");
      for(const m of layout.messages){
        if(m.from===m.to){
          const d=`M${m.fromX},${m.y} L${m.fromX+44},${m.y} L${m.fromX+44},${m.y+22} L${m.fromX+4},${m.y+22}`;
          msgG.append(svgEl("path",{d,fill:"none",stroke:"#3d6488","stroke-width":"1.6","stroke-dasharray":m.dashed?"5 4":null,"marker-end":`url(#${markerId})`}));
          if(m.label){
            const t=svgEl("text",{x:m.fromX+50,y:m.y+12,style:"fill:#1f4366;font-size:12px"});
            t.textContent=m.label;
            msgG.append(t);
          }
        }else{
          const dirSign=m.toX>m.fromX?1:-1;
          const x2=m.toX-dirSign*4;
          msgG.append(svgEl("line",{x1:m.fromX,y1:m.y,x2,y2:m.y,stroke:"#3d6488","stroke-width":"1.7","stroke-dasharray":m.dashed?"5 4":null,"marker-end":`url(#${markerId})`}));
          if(m.label){
            const mid=(m.fromX+m.toX)/2;
            const bm=measureLabel(m.label,12);
            msgG.append(svgEl("rect",{x:mid-bm.width/2-5,y:m.y-21,width:bm.width+10,height:18,rx:4,fill:"#f8fbfe"}));
            const t=svgEl("text",{x:mid,y:m.y-9,"text-anchor":"middle",style:"fill:#1f4366;font-size:12px"});
            t.textContent=m.label;
            msgG.append(t);
          }
        }
      }
      viewport.append(msgG);
    }else{
      const kindName=layout.type==="state"?"状态图":"流程图";
      statusTag.textContent=`${kindName} · ${layout.nodes.length} 节点 · ${layout.edges.length} 连线`;

      // Subgraph layer
      const sgLayer=svgEl("g",{class:"diagramSubgraphs"});
      for(const sg of layout.subgraphs){
        const group=svgEl("g");
        const rect=svgEl("rect",{rx:10,ry:10,fill:"rgba(225,240,255,0.45)",stroke:"#9cc0e4","stroke-width":"1.3","stroke-dasharray":"5 4"});
        const label=svgEl("text",{style:"fill:#2c5a87;font-size:12px;font-weight:600"});
        label.textContent=sg.title;
        group.append(rect,label);
        sgLayer.append(group);
        sgRefs.push({sg,group,rect,label});
      }
      viewport.append(sgLayer);

      // Edge layer (detect reverse pairs so bidirectional edges don't overlap)
      const edgeLayer=svgEl("g",{class:"diagramEdges"});
      const pairCounts=new Map();
      for(const e of layout.edges){
        const key=e.from<e.to?`${e.from}|${e.to}`:`${e.to}|${e.from}`;
        pairCounts.set(key,(pairCounts.get(key)||0)+1);
      }
      const pairSeen=new Map();
      for(const e of layout.edges){
        const key=e.from<e.to?`${e.from}|${e.to}`:`${e.to}|${e.from}`;
        const total=pairCounts.get(key)||1;
        const idx=pairSeen.get(key)||0;
        pairSeen.set(key,idx+1);
        const offset=total>1?(idx-(total-1)/2)*28:0;

        const path=svgEl("path",{
          fill:"none",
          stroke:"#4a6f92",
          "stroke-width":e.style==="thick"?"2.8":"1.7",
          "stroke-dasharray":e.style==="dashed"?"6 4":null,
          "marker-end":(e.arrow==="end"||e.arrow==="both")?`url(#${markerId})`:null,
          "marker-start":e.arrow==="both"?`url(#${markerId})`:null
        });
        edgeLayer.append(path);
        let labelG=null;
        if(e.label){
          const lm=measureLabel(e.label,12);
          labelG=svgEl("g",{class:"diagramEdgeLabel"});
          labelG.append(svgEl("rect",{x:-lm.width/2-6,y:-lm.height/2-2,width:lm.width+12,height:lm.height+4,rx:5,fill:"#ffffff",stroke:"#d2e2f2","stroke-width":"1"}));
          const lt=svgEl("text",{x:0,y:0,"text-anchor":"middle","dominant-baseline":"central",style:"fill:#244b72;font-size:12px"});
          lt.textContent=e.label;
          labelG.append(lt);
          edgeLayer.append(labelG);
        }
        edgeRefs.push({edge:e,path,labelG,offset});
      }
      viewport.append(edgeLayer);

      // Node layer with drag-to-move interaction
      const nodeLayer=svgEl("g",{class:"diagramNodes"});
      for(const node of layout.nodes){
        const g=buildNodeShapeSvg(node);
        g.addEventListener("pointerdown",ev=>{
          if(ev.button!==0)return;
          ev.stopPropagation();
          g.setPointerCapture(ev.pointerId);
          g.classList.add("dragging");
          const startX=ev.clientX,startY=ev.clientY;
          const origX=node.x,origY=node.y;
          const onMove=mv=>{
            node.x=Math.round(origX+(mv.clientX-startX)/scale);
            node.y=Math.round(origY+(mv.clientY-startY)/scale);
            g.setAttribute("transform",`translate(${node.x},${node.y})`);
            updateEdges();
            updateSubgraphs();
          };
          const onUp=()=>{
            g.classList.remove("dragging");
            g.removeEventListener("pointermove",onMove);
            g.removeEventListener("pointerup",onUp);
            g.removeEventListener("pointercancel",onUp);
          };
          g.addEventListener("pointermove",onMove);
          g.addEventListener("pointerup",onUp);
          g.addEventListener("pointercancel",onUp);
        });
        nodeLayer.append(g);
      }
      viewport.append(nodeLayer);
      updateEdges();
      updateSubgraphs();
    }
    requestAnimationFrame(fitView);
  }

  // Pan background & wheel zoom
  stage.addEventListener("pointerdown",ev=>{
    if(ev.button!==0||ev.target.closest(".diagramNode"))return;
    stage.setPointerCapture(ev.pointerId);
    stage.classList.add("panning");
    const sx=ev.clientX,sy=ev.clientY,ox=tx,oy=ty;
    const onMove=mv=>{tx=ox+(mv.clientX-sx);ty=oy+(mv.clientY-sy);applyTransform();};
    const onUp=()=>{
      stage.classList.remove("panning");
      stage.removeEventListener("pointermove",onMove);
      stage.removeEventListener("pointerup",onUp);
      stage.removeEventListener("pointercancel",onUp);
    };
    stage.addEventListener("pointermove",onMove);
    stage.addEventListener("pointerup",onUp);
    stage.addEventListener("pointercancel",onUp);
  });

  stage.addEventListener("wheel",ev=>{
    if(compact&&!ev.ctrlKey)return;
    ev.preventDefault();
    const rect=stage.getBoundingClientRect();
    const mx=ev.clientX-rect.left,my=ev.clientY-rect.top;
    const factor=ev.deltaY<0?1.12:1/1.12;
    const next=Math.max(0.25,Math.min(3.5,scale*factor));
    tx=mx-(mx-tx)*(next/scale);
    ty=my-(my-ty)*(next/scale);
    scale=next;
    applyTransform();
  },{passive:false});

  // Toolbar controls
  function mkBtn(label,onClick,title=""){
    const b=document.createElement("button");
    b.type="button";
    b.textContent=label;
    if(title)b.title=title;
    b.onclick=onClick;
    return b;
  }

  toolbar.append(statusTag);
  const spacer=document.createElement("span");
  spacer.className="grow";
  toolbar.append(spacer);

  if(compact){
    if(typeof options.onOpenCanvas==="function"){
      toolbar.append(mkBtn("在画布编辑",()=>options.onOpenCanvas(code),"在侧边画布中放大并编辑节点图"));
    }
    toolbar.append(mkBtn("适应",fitView,"自适应画布大小"));
    toolbar.append(mkBtn("源码",()=>{sourcePre.hidden=!sourcePre.hidden;},"显示或隐藏 Mermaid 源码"));
    toolbar.append(mkBtn("复制",()=>{if(typeof copyWorkbenchText==="function")copyWorkbenchText(code,"复制 Mermaid");},"复制 Mermaid 源码"));
  }else{
    const tplSel=document.createElement("select");
    tplSel.className="diagramTemplateSel";
    tplSel.setAttribute("aria-label","选择流程图模板");
    const ph=document.createElement("option");
    ph.value="";ph.textContent="光学模板…";
    tplSel.append(ph);
    for(const t of DIAGRAM_TEMPLATES){
      const o=document.createElement("option");
      o.value=t.id;o.textContent=t.name;
      tplSel.append(o);
    }
    tplSel.onchange=()=>{
      const hit=DIAGRAM_TEMPLATES.find(t=>t.id===tplSel.value);
      if(!hit)return;
      textarea.value=hit.code;
      renderDiagram(hit.code,true);
      if(typeof options.onChange==="function")options.onChange(hit.code,hit.name);
      tplSel.value="";
    };
    toolbar.append(tplSel);
    toolbar.append(mkBtn("＋",()=>{scale=Math.min(3.5,scale*1.18);applyTransform();},"放大"));
    toolbar.append(mkBtn("−",()=>{scale=Math.max(0.25,scale/1.18);applyTransform();},"缩小"));
    toolbar.append(mkBtn("适应",fitView,"自适应画布大小"));
    toolbar.append(mkBtn("自动排布",()=>renderDiagram(code,true),"重置手动拖拽并自动排布"));
    const editBtn=mkBtn(editorVisible?"隐藏源码":"编辑源码",()=>{
      editorVisible=!editorVisible;
      editorWrap.hidden=!editorVisible;
      editBtn.textContent=editorVisible?"隐藏源码":"编辑源码";
      requestAnimationFrame(fitView);
    },"切换 Mermaid 源码编辑区");
    toolbar.append(editBtn);
    toolbar.append(mkBtn("SVG",()=>{
      if(!layout||layout.error||typeof saveBlob!=="function")return;
      const xml=serializeSvgString(svg,layout);
      const fname=(options.title||"diagram").replace(/[\\/:*?"<>|]/g,"_")+".svg";
      saveBlob(new Blob([xml],{type:"image/svg+xml;charset=utf-8"}),fname);
    },"导出 SVG 矢量图"));
    toolbar.append(mkBtn("PNG",()=>{
      if(!layout||layout.error)return;
      const fname=(options.title||"diagram").replace(/[\\/:*?"<>|]/g,"_")+".png";
      exportDiagramPng(svg,layout,fname);
    },"导出高清 PNG"));
  }

  let debounceTimer=null;
  textarea.addEventListener("input",()=>{
    clearTimeout(debounceTimer);
    debounceTimer=setTimeout(()=>{
      renderDiagram(textarea.value,false);
      if(typeof options.onChange==="function")options.onChange(textarea.value);
    },180);
  });

  const bodyRow=document.createElement("div");
  bodyRow.className="diagramMainArea";
  bodyRow.append(stage,editorWrap);

  root.append(toolbar,errBox,bodyRow,sourcePre);
  container.append(root);
  renderDiagram(code,true);

  return {
    setCode(nextCode){textarea.value=nextCode;renderDiagram(nextCode,true);},
    getCode(){return code;},
    fit:fitView
  };
}

if(typeof module!=="undefined"&&module.exports){
  module.exports={parseMermaidDiagram,layoutDiagram,DIAGRAM_TEMPLATES};
}
