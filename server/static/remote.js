const sid=document.body.dataset.session, canvas=document.querySelector('#screen'), ctx=canvas.getContext('2d');
const state=document.querySelector('#state'), hint=document.querySelector('#hint');
const ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws/remote/'+sid+'/browser');
ws.binaryType='blob';let control=false, lastMove=0, drawing=false, pending=null, remoteError=false;
function send(event){if(control&&ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify(event))}
async function draw(){
 if(drawing)return;drawing=true;
 try{while(pending){const blob=pending;pending=null;const img=await createImageBitmap(blob);
 if(canvas.width!==img.width||canvas.height!==img.height){canvas.width=img.width;canvas.height=img.height}
 ctx.drawImage(img,0,0);img.close()}}catch{state.textContent='Lỗi hình ảnh'}finally{drawing=false}
}
ws.onmessage=e=>{if(typeof e.data==='string'){const m=JSON.parse(e.data);
 if(m.type==='error'){remoteError=true;control=false;state.textContent='Remote không khả dụng';hint.textContent=m.message;
 if(window.parent!==window)window.parent.postMessage({type:'factorymonitor-remote-error',message:m.message},location.origin)}
 if(m.type==='status'){control=m.mode==='control';state.textContent=m.status==='active'?'Đã kết nối':'Đang chờ máy trạm';
 hint.textContent=control?'Nhấp vào màn hình để điều khiển.':'Chế độ xem màn hình.'}
 }else{pending=e.data;draw()}};
ws.onclose=()=>{control=false;if(!remoteError)state.textContent='Đã ngắt kết nối'};
ws.onerror=()=>{if(!remoteError)state.textContent='Lỗi kết nối'};
function point(e){const r=canvas.getBoundingClientRect();return {x:Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),y:Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))}}
const buttons=['left','middle','right'];
canvas.onpointermove=e=>{if(Date.now()-lastMove>33){send({type:'move',...point(e)});lastMove=Date.now()}};
canvas.onpointerdown=e=>{e.preventDefault();canvas.focus();canvas.setPointerCapture(e.pointerId);if(buttons[e.button])send({type:'down',...point(e),button:buttons[e.button]})};
canvas.onpointerup=e=>{e.preventDefault();if(buttons[e.button])send({type:'up',...point(e),button:buttons[e.button]})};
canvas.oncontextmenu=e=>e.preventDefault();
canvas.addEventListener('wheel',e=>{e.preventDefault();send({type:'scroll',...point(e),delta:e.deltaY<0?3:-3})},{passive:false});
function keyName(e){
 const special={Enter:'enter',Tab:'tab',Escape:'esc',Backspace:'backspace',Delete:'delete',Space:'space',
 ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right',Home:'home',End:'end',PageUp:'pageup',
 PageDown:'pagedown',Insert:'insert',ShiftLeft:'shift',ShiftRight:'shift',ControlLeft:'ctrl',ControlRight:'ctrl',
 AltLeft:'alt',AltRight:'alt',MetaLeft:'win',MetaRight:'win',CapsLock:'capslock',NumLock:'numlock',
 Minus:'-',Equal:'=',BracketLeft:'[',BracketRight:']',Backslash:'\\',Semicolon:';',Quote:"'",Comma:',',Period:'.',Slash:'/'};
 if(special[e.code])return special[e.code];if(/^Key[A-Z]$/.test(e.code))return e.code.slice(3).toLowerCase();
 if(/^Digit[0-9]$/.test(e.code))return e.code.slice(5);if(/^F([1-9]|1[0-2])$/.test(e.code))return e.code.toLowerCase();return null;
}
for(const type of ['keydown','keyup'])canvas.addEventListener(type,e=>{const key=keyName(e);if(control&&key){e.preventDefault();if(!e.repeat)send({type,key})}});
canvas.onblur=()=>send({type:'release'});window.onblur=()=>send({type:'release'});
document.querySelector('#stop').onclick=async()=>{try{await fetch('/api/v1/remote-sessions/'+sid+'/end',{method:'POST'})}finally{ws.close();location.href='/'}};
