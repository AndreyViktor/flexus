import{$,el,call}from"./ui.js";
import*as views from"./views.js";
import{assistant}from"./assistant.js";
// still: the periodic update never redraws it, because the person types or reads a result there.
const SECTIONS=[["status","Status",views.status],["tarefas","Tarefas",views.tasks],["custos","Custos",views.costs,{filter:true}],["desempenho","Desempenho",views.performance],["qualidade","Qualidade",views.quality],["experimento","Experimento",views.experiment],["workflows","Workflows",views.workflows],["projetos","Projetos",views.projects],["configuracao","Configuração",views.configuration,{still:true}],["assistente","Assistente",assistant,{still:true}]];
const ctx={overview:null,data:null,project:null,purpose:"delivery",argument:null,choose(id){ctx.project=id;ctx.data=null;$("view").replaceChildren();$("project").value=id;try{localStorage.setItem("flexus-project",id)}catch{}load(true)}};
let shown=null,drawing=0,seen="";
const fail=e=>{$("error").textContent=`${e.message}. ${ctx.data?"Os valores abaixo são da última leitura.":""}`;$("error").hidden=false};
async function draw(){if(!ctx.data)return;const[id,argument]=location.hash.slice(1).split("/"),section=SECTIONS.find(s=>s[0]===id)||SECTIONS[0],options=section[3]||{},mine=++drawing;ctx.argument=argument||null;
 document.title=`${section[1]} · Flexus`;$("title").textContent=section[1];$("filters").hidden=!options.filter;for(const a of $("nav").children)a.toggleAttribute("aria-current",a.hash==="#"+section[0]);
 try{const nodes=await section[2](ctx);if(mine!==drawing)return;const open=[...$("view").querySelectorAll("details")].map(d=>d.open),same=shown===location.hash;$("view").replaceChildren(...nodes.filter(Boolean));$("tip").hidden=true;
  if(same)$("view").querySelectorAll("details").forEach((d,i)=>d.open=!!open[i]);else scrollTo(0,0);shown=location.hash}catch(e){fail(e)}}
const busy=()=>{const f=document.activeElement,s=SECTIONS.find(s=>s[0]===location.hash.slice(1).split("/")[0]);return s&&s[3]&&s[3].still&&shown===location.hash||f&&$("view").contains(f)&&f.matches("select,textarea,input")};
async function load(force){try{ctx.overview=await call("/api/projects");const list=ctx.overview.projects;
  if(!list.some(p=>p.id===ctx.project)){let kept=null;try{kept=localStorage.getItem("flexus-project")}catch{}ctx.project=(list.find(p=>p.id===kept)||list[0]).id}
  if($("project").options.length!==list.length)$("project").replaceChildren(...list.map(p=>el("option",{value:p.id},p.name)));$("project").value=ctx.project;
  const wanted=ctx.project,data=await call("/api/projects/"+wanted);if(wanted!==ctx.project)return;ctx.data=data;$("error").hidden=true;$("at").textContent="Atualizado às "+new Date(data.at).toLocaleTimeString("pt-BR");
  // Without a change there is nothing to redraw, and the keyboard focus stays where it is. A running cycle counts time.
  const now=JSON.stringify([ctx.overview,{...data,at:null}]),changed=now!==seen||data.cycles.some(c=>c.state==="running");seen=now;
  if(force||changed&&!busy())await draw()}catch(e){fail(e)}}
$("nav").append(...SECTIONS.map(([id,label])=>el("a",{href:"#"+id},label)));
$("project").addEventListener("change",e=>ctx.choose(e.target.value));$("purpose").addEventListener("change",e=>{ctx.purpose=e.target.value;draw()});addEventListener("hashchange",draw);
(async function loop(first){await load(first);setTimeout(loop,document.hidden?60000:10000)})(true);
