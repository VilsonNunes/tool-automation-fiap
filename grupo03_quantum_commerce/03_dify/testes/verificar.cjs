// Valida os artefatos importáveis e executa os nós JavaScript da DSL. Não emula o LLM.
const fs=require('node:fs'),path=require('node:path'),yaml=require('yaml'),assert=require('node:assert/strict');
const load=file=>yaml.parse(fs.readFileSync(path.resolve(__dirname,'..',file),'utf8'));
const app=load("grupo03_agente.yml"),dsl=load("create_discount_coupon.yml").workflow,api=load("get_delivery_status.openapi.json");
assert.equal(app.app.mode,"agent-chat");assert.equal(app.model_config.model.name,"fiap-standard");
assert.equal(app.model_config.agent_mode.max_iteration,5);
assert.deepEqual(app.model_config.agent_mode.tools.map(t=>t.tool_name),['get_delivery_status','create_discount_coupon']);
assert.equal(api.paths["/bridge/lookup"].post.operationId,"get_delivery_status");
const nodes=Object.fromEntries(dsl.graph.nodes.map(n=>[n.id,n.data]));
const edges=dsl.graph.edges;
const visited=new Set();
function check(id,prior=[]){
 assert(!prior.includes(id));visited.add(id);
 const node=nodes[id];assert(node);
 if(node.type==="code")new Function(node.code);
 const refs=[...(node.variables||[]).map(v=>v.value_selector),...(node.type==="end"?node.outputs.map(o=>o.value_selector):[]),...(node.cases||[]).flatMap(c=>c.conditions.map(v=>v.variable_selector)),...[...JSON.stringify(node).matchAll(/{{#(\d+)\.(\w+)#}}/g)].map(m=>[m[1],m[2]])];
 for(const ref of refs.filter(Boolean)){assert(prior.includes(ref[0]));if(nodes[ref[0]].type==="code")assert(nodes[ref[0]].outputs[ref[1]])}
 if(node.type==="http-request"){assert.equal(node.timeout.read,5);assert(node.headers.includes("grupo-03"));assert(!node.retry_config.retry_enabled)}
 const next=edges.filter(e=>e.source===id);if(!next.length)assert.equal(node.type,"end");
 for(const e of next)check(e.target,[...prior,id])
}
check("100");assert.equal(visited.size,Object.keys(nodes).length);
async function tool(input){
 let id='100';const state={env:{QC_URL:process.env.QC_URL,QC_DIFY_TOOL_TOKEN:process.env.QC_DIFY_TOOL_TOKEN}};
 const get=([i,k])=>state[i][k],expand=s=>s.replace(/{{#(\w+)\.(\w+)#}}/g,(_,i,k)=>get([i,k]));
 for(let step=0;step<12;step++){
  const node=nodes[id];let handle='source';
  if(node.type==='start')state[id]=input;
  if(node.type==='code'){
    const vars=Object.fromEntries(node.variables.map(v=>[v.variable,get(v.value_selector)]));
    state[id]=new Function('args',node.code+'\nreturn main(args)')(vars)
  }
  if(node.type==='if-else'){
   const cond=node.cases[0].conditions[0];handle=get(cond.variable_selector)===cond.value?'true':'false'
  }
  if(node.type==='http-request'){
   const headers=Object.fromEntries(node.headers.split('\n').map(line=>[line.split(':')[0],expand(line.slice(line.indexOf(':')+1))]));
   const url=expand(node.url);assert(url.startsWith("http://127.0.0.1:"));
   const r=await fetch(url,{method:node.method.toUpperCase(),headers,body:expand(node.body.data[0].value),signal:AbortSignal.timeout(5000)});
   state[id]={body:await r.text(),status_code:r.status}
  }
  if(node.type==='end')return JSON.parse(get(node.outputs[0].value_selector));
  id=edges.find(e=>e.source===id&&e.sourceHandle===handle).target
 }
 throw Error("Grafo inválido")
}
if(process.argv.includes('--stdio')){
 const rl=require("node:readline").createInterface({input:process.stdin});
 (async()=>{for await(const line of rl) console.log(JSON.stringify(await tool(JSON.parse(line))))})()
}else{
 const key=require("node:crypto").randomUUID(),validate=new Function("args",nodes['110'].code+'\nreturn main(args)');
 for(const n of [0,10,10.01,25,25.01,100,101,-1]){
  const out=validate({request_id:key,acao:"solicitar",order_id:"ORD-2026-10023",percentual:n,motivo:"Atraso"});
  assert.equal(out.rota,n>0&&n<=100?'ok':'erro')
 }
 console.log("DSL, OpenAPI, agente e oito fronteiras de percentual verificados.")
}
