/* Framework-independent movable avatar. Only position is stored locally. */
(()=>{'use strict';
function bind(button,options={}){
 let alive=true,start=null,moved=false,suppressUntil=0;const key='argws-position:'+options.key;
 function place(x,y){const margin=8,w=button.offsetWidth||58,h=button.offsetHeight||58;const pos={x:Math.min(Math.max(margin,x),Math.max(margin,innerWidth-w-margin)),y:Math.min(Math.max(margin,y),Math.max(margin,innerHeight-h-margin))};button.style.left=pos.x+'px';button.style.top=pos.y+'px';button.style.right='auto';button.style.bottom='auto';return pos;}
 function save(){const rect=button.getBoundingClientRect();try{localStorage.setItem(key,JSON.stringify({x:rect.x/innerWidth,y:rect.y/innerHeight}));}catch{}}
 function restore(){try{const pos=JSON.parse(localStorage.getItem(key));if(pos&&Number.isFinite(pos.x)&&Number.isFinite(pos.y))place(pos.x*innerWidth,pos.y*innerHeight);}catch{}}
 function down(e){if(button.disabled||e.button!==0)return;const rect=button.getBoundingClientRect();start={x:e.clientX,y:e.clientY,left:rect.left,top:rect.top,id:e.pointerId};moved=false;button.setPointerCapture(e.pointerId);}
 function move(e){if(!start||start.id!==e.pointerId)return;const dx=e.clientX-start.x,dy=e.clientY-start.y;if(Math.hypot(dx,dy)>6)moved=true;if(moved){e.preventDefault();place(start.left+dx,start.top+dy);}}
 function up(e){if(!start||start.id!==e.pointerId)return;if(moved){save();suppressUntil=performance.now()+400;}if(button.hasPointerCapture(e.pointerId))button.releasePointerCapture(e.pointerId);start=null;}
 function click(e){if(performance.now()<suppressUntil){e.preventDefault();e.stopImmediatePropagation();return;}options.toggle?.();}
 function keyboard(e){if(!e.altKey||!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home'].includes(e.key))return;e.preventDefault();const rect=button.getBoundingClientRect();if(e.key==='Home')place(innerWidth-78,innerHeight-78);else place(rect.x+({ArrowLeft:-20,ArrowRight:20}[e.key]||0),rect.y+({ArrowUp:-20,ArrowDown:20}[e.key]||0));save();}
 function resize(){if(!alive||!button.style.left)return;const r=button.getBoundingClientRect();if(r.width&&r.height)place(r.x,r.y);}
 button.style.touchAction='none';button.title='Assistente · arraste para mover · Alt + setas para reposicionar';button.addEventListener('pointerdown',down);button.addEventListener('pointermove',move);button.addEventListener('pointerup',up);button.addEventListener('pointercancel',up);button.addEventListener('click',click,true);button.addEventListener('keydown',keyboard);window.addEventListener('resize',resize);restore();
 return{destroy(){alive=false;button.removeEventListener('pointerdown',down);button.removeEventListener('pointermove',move);button.removeEventListener('pointerup',up);button.removeEventListener('pointercancel',up);button.removeEventListener('click',click,true);button.removeEventListener('keydown',keyboard);window.removeEventListener('resize',resize);},update(disabled,expanded){button.disabled=disabled;button.setAttribute('aria-expanded',String(expanded));}};
}
function mount(container,options={}){
 const b=document.createElement('button');b.type='button';b.className='argws-launcher';b.setAttribute('aria-label','Abrir assistente');b.setAttribute('aria-haspopup','dialog');b.setAttribute('aria-expanded','false');
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 40 40');svg.setAttribute('fill','none');svg.setAttribute('stroke','currentColor');svg.setAttribute('stroke-width','1.8');svg.setAttribute('aria-hidden','true');
 for(const [name,attrs]of [['rect',{x:6,y:10,width:28,height:23,rx:9}],['path',{d:'M20 6v4M3 19v6M37 19v6M15 27h10'}],['circle',{cx:14,cy:19,r:2}],['circle',{cx:26,cy:19,r:2}],['circle',{cx:20,cy:5,r:1.7}]]){const part=document.createElementNS(ns,name);for(const[k,v]of Object.entries(attrs))part.setAttribute(k,String(v));svg.append(part);}b.append(svg);container.append(b);const handler=bind(b,options);return{...handler,element:b,destroy(){handler.destroy();b.remove();}};
}
window.ARGWSLauncher={version:'0.7.1',bind,mount};
})();
