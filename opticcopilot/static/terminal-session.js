"use strict";

// 终端只放在当前标签的内存中。关闭面板或切换标签时复用同一个屏幕和连接。
function projectTerminal(tab){
  if(tab.terminal)return tab.terminal;
  const view=document.createElement("section"),screen=document.createElement("div");
  const state=reportElement("span","尚未连接"),key=terminalPassword();
  view.className="terminalSession";
  screen.className="terminalScreen";
  state.setAttribute("role","status");
  let socket,term,fit,ready=false;
  const send=message=>{if(ready&&socket.readyState===WebSocket.OPEN)socket.send(JSON.stringify(message));};
  const connect=control("启动会话",start);
  connect.className="primary";
  const interrupt=control("中断 Ctrl+C",()=>{send({input:"\x03"});term.focus();});
  const exit=control("退出会话",()=>{
    send({close:true});
    state.textContent="正在退出…";
    ready=false;draw();
  });
  const clear=control("清除回滚",()=>{term.clear();term.focus();});
  const copy=control("复制选区",()=>copyWorkbenchText(term.getSelection()));
  const attach=control("选区加入对话",()=>{
    const text=term.getSelection();
    if(!text)return;
    $("workspaceInfo").close();
    composeAgent("请分析以下本机终端输出。\n"+text);
  });
  function draw(){
    key.hidden=connect.hidden=!!socket;
    interrupt.disabled=exit.disabled=!ready;
    clear.disabled=!term;
    copy.disabled=attach.disabled=!term?.hasSelection();
    screen.hidden=!term;
    if(term)term.options.disableStdin=!ready;
  }
  function layout(){
    if(!term||!screen.clientWidth||!screen.clientHeight)return;
    fit.fit();
  }
  const observer=new ResizeObserver(layout);
  observer.observe(screen);
  function start(){
    if(!key.value){state.textContent="请输入终端令牌";key.focus();return;}
    const url=new URL("/api/terminal/session",location.href);
    url.protocol=location.protocol==="https:"?"wss:":"ws:";
    const ws=socket=new WebSocket(url);
    state.textContent="连接中…";draw();
    let token=key.value;
    key.value="";
    ws.onopen=()=>{
      term?.dispose();
      term=new Terminal({cursorBlink:true,scrollback:5000,fontSize:14,lineHeight:1.2,
        fontFamily:"Consolas, 'Liberation Mono', monospace",disableStdin:true,
        theme:{background:"#101f2c",foreground:"#e4eff5",cursor:"#72dac8",selectionBackground:"#315879"}});
      fit=new FitAddon.FitAddon();
      term.loadAddon(fit);screen.hidden=false;term.open(screen);layout();
      term.onData(input=>send({input}));
      term.onResize(({rows,cols})=>send({resize:{rows,cols}}));
      term.onSelectionChange(()=>{copy.disabled=attach.disabled=!term.hasSelection();});
      ws.send(JSON.stringify({key:token,cols:term.cols,rows:term.rows}));
      token="";
    };
    let ended;
    ws.onmessage=event=>{
      const message=JSON.parse(event.data);
      if(message.pid){
        ready=true;draw();layout();renderProjectTabs();
        if(screen.clientWidth)term.focus();
        send({resize:{rows:term.rows,cols:term.cols}});
        state.textContent="运行中 · PID "+message.pid;
      }
      if(message.output)term.write(message.output,()=>{
        if(ws===socket)send({rendered:true});
      });
      if(message.exited)ended="已退出"+(message.exit_code==null?"":" · 退出码 "+message.exit_code);
    };
    ws.onclose=event=>{
      token="";ready=false;socket=null;
      state.textContent=event.reason||ended||(event.wasClean?"会话已结束":"连接中断，请检查本机服务和 WebSocket 依赖");
      draw();renderProjectTabs();
    };
  }
  key.onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing){e.preventDefault();start();}};
  view.append(bar(state,key,connect,interrupt,exit),screen,bar(clear,copy,attach),
    reportElement("small","收起窗口后会话继续运行。退出会话、关闭工程或刷新页面会断开连接。选区内容仅在发送对话后交给模型。"));
  draw();
  tab.terminal={view,focus(){
    layout();
    if(ready)term.focus();else if(!socket)key.focus();
  },get active(){return !!socket;},dispose(){
    observer.disconnect();
    if(socket){
      socket.onmessage=socket.onopen=socket.onclose=null;
      socket.close();
    }
    term?.dispose();
    delete tab.terminal;
  }};
  return tab.terminal;
}
