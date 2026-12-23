import{el,usd,card,call}from"./ui.js";
// The conversation lives in this page only: reloading it starts another one.
const talks=new Map;
const LABELS={efficient:"Econômico",coding:"Equilibrado",frontier:"Mais capaz"};
export function assistant(ctx){const c=ctx.overview.chat;
 const talk=talks.get(ctx.project)||{messages:[],session:null,running:null};talks.set(ctx.project,talk);
 const skill=el("select",{id:"skill"},el("option",{value:""},"Automática"),c.skills.map(s=>el("option",{value:s.id},s.title))),model=el("select",{},c.models.map(m=>el("option",{value:m},LABELS[m]||m))),text=el("textarea",{maxlength:8000,"aria-label":"Mensagem",placeholder:"Descreva o que você precisa: uma ideia, um erro, uma dúvida"}),hint=el("div",{class:"soft",role:"status"}),list=el("div",{class:"talk","aria-live":"polite"}),send=el("button",{class:"button primary",type:"button"},"Enviar"),stop=el("button",{class:"button",type:"button",hidden:true},"Parar"),fresh=el("button",{class:"button",type:"button"},"Nova conversa");
 const title=id=>(c.skills.find(s=>s.id===id)||{}).title;let suggested="explain",timer,asked=0;
 const tell=()=>{const id=skill.value||suggested,s=c.skills.find(s=>s.id===id);hint.textContent=text.value.trim()||skill.value?`${s.title}: ${s.hint}.`:"A skill é escolhida pelo texto, antes do envio, e você pode trocá-la."};
 const suggest=async()=>{const mine=++asked,found=text.value.trim()?(await call("/api/skill",{text:text.value})).skill:"explain";if(mine===asked){suggested=found;tell()}};
 text.addEventListener("input",()=>{clearTimeout(timer);timer=setTimeout(()=>suggest().catch(()=>{}),250)});skill.addEventListener("change",tell);
 const draw=()=>{list.replaceChildren(...talk.messages.map(m=>m.mine?el("div",{class:"card message mine"},m.text):el("div",{class:"card message"},el("div",{class:"soft"},title(m.skill)+(m.state==="running"?m.tool?` · consultando arquivos (${m.tool})`:" · respondendo":m.state==="stopped"?" · interrompida":"")+(m.cost!=null?` · ${usd(m.cost)}`:"")),m.text||(m.state==="running"?"…":""),m.error?el("p",{},"✕ "+m.error):null)));
  const busy=!!talk.running;send.disabled=busy||!c.enabled;stop.hidden=!busy;fresh.disabled=busy||!talk.messages.length};
 const follow=async()=>{while(talk.running){try{const a=await call("/api/chat/"+talk.running);Object.assign(talk.messages.at(-1),a);if(a.state!=="running"){talk.session=a.session||talk.session;talk.running=null}}catch(e){Object.assign(talk.messages.at(-1),{state:"failed",error:e.message});talk.running=null}talk.draw();if(talk.running)await new Promise(r=>setTimeout(r,700))}};
 send.addEventListener("click",async()=>{const value=text.value.trim();if(!value||talk.running)return;send.disabled=true;clearTimeout(timer);try{await suggest();const id=skill.value||suggested,answer=await call("/api/chat",{project:ctx.project,text:value,skill:id,model:model.value,session:talk.session});talk.messages.push({mine:true,text:value},{skill:id,text:"",state:"running"});talk.running=answer.id;text.value="";draw();follow()}catch(e){draw();hint.textContent=e.message}});
 stop.addEventListener("click",()=>call("/api/chat/stop",{project:ctx.project}).catch(e=>hint.textContent=e.message));fresh.addEventListener("click",()=>{talk.messages=[];talk.session=null;draw()});
 // The person may leave the section and come back while an answer arrives: the current list is the one drawn.
 talk.draw=draw;draw();tell();
 return[c.enabled?null:el("div",{class:"card"},"Assistente desligado. Inicie o painel com --enable-chat para permitir o envio."),list,
  card(null,null,text,el("div",{class:"note"},hint),el("div",{class:"row note"},el("label",{},"Skill ",skill),el("label",{},"Modelo ",model),send,stop,fresh),el("div",{class:"soft note"},`Só lê o projeto. Cada envio usa sua conta do Claude, com teto de ${usd(c.budget)} por mensagem, e divide a cota com os ciclos. O consumo não entra nos gráficos.`)),
  card("Skills",null,el("div",{class:"steps"},c.skills.map(s=>el("div",{class:"step"},el("strong",{},s.title),el("div",{class:"soft"},s.hint+".")))))]}
