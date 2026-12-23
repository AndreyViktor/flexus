// Shared pieces. Every value enters the page as text, never as HTML.
export const $=id=>document.getElementById(id);
export function el(tag,attrs={},...kids){const n=document.createElement(tag);for(const[k,v]of Object.entries(attrs)){if(v==null||v===false)continue;if(k==="style")n.style.cssText=v;else if(k==="on"){for(const[e,f]of Object.entries(v))n.addEventListener(e,f)}else n.setAttribute(k,v===true?"":v)}n.append(...kids.flat().filter(k=>k!=null));return n}
export const NAMES={technical_planner:"Planner",tester:"Tester",developer:"Developer",reviewer:"Reviewer"};
export const PURPOSES={implementation:"Implementação",experiment:"Experimento",preparation:"Preparação"};
const STATES={running:["●","Rodando","good"],finished:["✓","Concluído","good"],stopped:["✕","Parado","critical"],lost:["✕","Runner ausente","critical"],unknown:["?","Não verificado","warning"],waiting_quota:["◌","Esperou cota","warning"],waiting_provider:["◌","Esperou o provedor","warning"],interrupted:["✕","Interrompido","warning"],paused:["◌","Pausado","warning"],cancelled:["✕","Cancelado","warning"],
 DONE:["✓","Concluída","good"],TODO:["○","A fazer","soft"],IN_PROGRESS:["●","Em andamento","single"],BLOCKED:["✕","Bloqueada","critical"],DEFERRED:["◌","Adiada","soft"]};
export const CAUSES={delivery:"entrega",quota:"cota",provider:"provedor",configuration:"configuração",security:"segurança",permission:"permissão",interrupted:"interrupção",human:"espera humana"};
export const cause=c=>CAUSES[c]||c;
export function badge(state,why){const[icon,label,color]=STATES[state]||["◌",state,"warning"];return el("span",{},el("span",{style:`color:var(--${color})`,"aria-hidden":"true"},icon+" "),label,why?el("span",{class:"soft"}," · "+cause(why)):null)}
const compact=new Intl.NumberFormat("pt-BR",{notation:"compact",maximumFractionDigits:1});
export const NONE="—";
export const usd=v=>v==null?NONE:"US$ "+v.toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2});
export const count=v=>v==null?NONE:compact.format(v);
export const percent=v=>v==null?NONE:Math.round(100*v)+"%";
export function time(s){if(s==null)return NONE;s=Math.max(0,Math.round(s));const h=Math.floor(s/3600),m=Math.floor(s%3600/60);return h?`${h} h ${m} min`:m?`${m} min`:`${s} s`}
export const when=t=>t?new Date(t).toLocaleString("pt-BR",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"}):NONE;
export const since=t=>(Date.now()-new Date(t))/1000;
export const plural=(n,one,many)=>`${n} ${n===1?one:many}`;
export const known=(rows,key)=>rows.map(r=>r[key]).filter(v=>v!=null);
export const sum=(rows,key)=>{const v=known(rows,key);return v.length?v.reduce((a,b)=>a+b,0):null};
export const median=v=>{if(!v.length)return null;v=[...v].sort((a,b)=>a-b);const m=v.length>>1;return v.length%2?v[m]:(v[m-1]+v[m])/2};
export function group(rows,key){const found=new Map;for(const r of rows){const k=key(r);if(!found.has(k))found.set(k,[]);found.get(k).push(r)}return found}
export const key=name=>el("span",{class:"key",style:`background:var(--${name})`});
export const role=name=>name?el("span",{},key(name),NAMES[name]||name):NONE;
export const agent=s=>`${s.model||"modelo não informado"} · ${s.effort||"esforço padrão"}`;
export const card=(title,note,...kids)=>el("section",{class:"card"},title?el("h3",{},title):null,note?el("div",{class:"soft"},note):null,...kids);
export const stats=(...items)=>el("div",{class:"stats"},items.map(([label,value])=>el("div",{},el("span",{class:"soft"},label),el("b",{class:"num"},value))));
export const legend=(names,labels=NAMES)=>el("div",{class:"row legend"},names.map(n=>el("span",{},key(n),labels[n])));
// head: [label, alignment], where 1 is a number and 2 is a text that wraps.
export const table=(head,rows)=>el("div",{class:"scroll"},el("table",{},el("thead",{},el("tr",{},head.map(([t,a])=>el("th",{class:a===1&&"n"},t)))),el("tbody",{},rows.map(r=>el("tr",{},r.map((c,i)=>el("td",{class:[,"n num","wide"][head[i][1]]},c)))))));
export const folded=(...kids)=>el("details",{},el("summary",{},"Ver em tabela"),...kids);
export function tip(node,text){const t=$("tip"),place=(x,y)=>{t.textContent=text;t.hidden=false;const b=t.getBoundingClientRect();t.style.left=Math.max(8,Math.min(x+12,innerWidth-b.width-8))+"px";t.style.top=Math.max(8,y-b.height-10)+"px"},hide=()=>t.hidden=true;
 node.tabIndex=0;node.setAttribute("role","img");node.setAttribute("aria-label",text);node.addEventListener("pointermove",e=>place(e.clientX,e.clientY));node.addEventListener("focus",()=>{const b=node.getBoundingClientRect();place(b.left,b.top)});node.addEventListener("pointerleave",hide);node.addEventListener("blur",hide);return node}
// rows: {label, node, parts: [{color, value, tip}], end, note}
export function bars(rows,width="52px"){const total=r=>r.parts.reduce((a,p)=>a+(p.value||0),0),max=Math.max(...rows.map(total),1e-9);
 return el("div",{style:`--label:${width}`},rows.map(r=>{const parts=r.parts.filter(p=>p.value);return el("div",{class:"bar"},r.node||el("span",{},r.label),el("div",{class:"track"},parts.map((p,i)=>tip(el("div",{class:"seg"+(i===parts.length-1?" last":""),style:`width:calc((100% - 170px)*${p.value/max});background:var(--${p.color})`}),p.tip)),el("span",{class:"end num"},r.end,r.note?el("span",{class:"soft"}," · "+r.note):null)))}))}
function ceiling(v){const p=10**Math.floor(Math.log10(v||1));return[1,2,3,4,6,8,10].map(m=>m*p).find(m=>m>=v)}
// days: {label, parts: [{color, value, tip}]}
export function columns(days,show){const top=ceiling(Math.max(...days.map(d=>d.parts.reduce((a,p)=>a+(p.value||0),0)),1e-9)),ticks=[0,.5,1];
 return el("div",{class:"columns"},el("div",{class:"axis num"},ticks.map(t=>el("span",{style:`bottom:${t*100}%`},show(t*top)))),el("div",{class:"plot"},ticks.slice(1).map(t=>el("i",{style:`bottom:${t*100}%`})),days.map(d=>{const parts=d.parts.filter(p=>p.value);return el("div",{class:"col"},parts.map((p,i)=>tip(el("div",{class:i===parts.length-1&&"last",style:`height:${100*p.value/top}%;background:var(--${p.color})`}),p.tip)))})),el("div",{class:"days num"},days.map(d=>el("span",{},d.label))))}
export async function call(path,body){const r=await fetch(path,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Flexus-Token":document.querySelector("meta[name=flexus-token]").content},body:JSON.stringify(body)}),d=await r.json();if(!r.ok)throw Error(d.error||r.status);return d}
