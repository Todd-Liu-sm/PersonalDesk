// 使用真正的临时证书、Dart 网络层、桌面任务库和一个独立 MCP 读写端。只在回环地址测试。
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { spawn } = require('node:child_process')
const { once } = require('node:events')
const root = path.resolve(__dirname,'../..')
fs.mkdirSync(path.join(root,'build'), { recursive:true })
const home = fs.mkdtempSync(path.join(root,'build/pair-'))
function load(name){
  const target=path.join(home,name+'.cjs')
  require('esbuild').buildSync({stdin:{contents:"module.exports = {...require('./tasks.ts'), ...require('./mobile.cjs')}",resolveDir:__dirname},platform:'node',bundle:true,outfile:target})
  return require(target)
}
async function test(){
  const db=load('tasks.ts')
  const tasks=db.taskStore(home), other=db.taskStore(home)
  const {mobile,certificate}=db
  const address='192.168.0.8'
  const backend=process.argv[2]
  const cert=(ip)=>certificate(backend || path.join(root,'.venv/Scripts/python.exe'),args=>backend ? args : [path.join(root,'start.py'), ...args],ip)
  const server=mobile(tasks,{interfaces:()=>[{address}],certificate:cert,bindAddress:'127.0.0.1'})
  try{
    const p=other.policy.read()
    for (const k of Object.keys(p.clients.codex))p.clients.codex[k]=true
    other.policy.save(p)
    const access=(act,x)=>other.access('codex',act,x)
    const {task:{id}}=access('create',{title:'电脑任务',request:'desk-1'})
    for(const [run,state,tokens,parent] of [['parent','running',100,null],['child','done',50,'parent'],['parent','done',null,null]]){
      access('report',{id,title:run,run,parent,state,tokens})
    }
    assert.equal(tasks.snapshot().events.filter(e=>e.run).length,2)
    assert.equal(access('get',{id}).runs.find(e=>e.run==='parent').tokens,100)
    assert.equal(access('changes',{id,after:0}).items.filter(e=>e.run).length,3)
    await assert.rejects(()=>server.start('lan:192.168.0.1',true))
    const pair=await server.start('lan:'+address,true)
    assert.ok(pair.lan&&pair.qr.startsWith('data:image/png'))
    const wrong=await cert(address)
    const bad=pair.url.slice(0,pair.url.lastIndexOf('.')+1)+wrong.der
    const dart=path.join(process.env.FLUTTER_ROOT,'bin/cache/dart-sdk/bin/dart.exe')
    const child=spawn(dart,['tool/verify_pair.dart'],{cwd:path.join(root,'mobile'),windowsHide:true,stdio:['pipe','inherit','inherit']})
    const finished=once(child,'exit')
    child.stdin.end(JSON.stringify({url:pair.url,wrongCertificate:bad}))
    assert.equal((await finished)[0],0)
    assert.equal(access('get',{id}).task.status,'done')
    assert.equal(access('get',{id}).decisions[0].body,'已复核')
    const t=access('list',{q:'手机 共享库 p1'}).items
    assert.equal(t.length,1)
    assert.equal(t[0].source,'mobile')
    console.log('桌面读取安卓端更新、DSH Go 连续进度折叠与完整历史通过')
  }finally{server.stop();tasks.close();other.close()}
}
test().catch(e=>{console.error(e.message.slice(0,180));process.exitCode=1})
