// Local demo acceptance. Creates two tasks and keeps their reports available for review.
const assert=require('node:assert/strict');
const {randomUUID}=require('node:crypto');
const fs=require('node:fs');
const {emails,password}=require('../.local/demo.json');
const base='http://127.0.0.1:8084/api/';
async function api(path,token,data,status){
 const form=data instanceof FormData;
 const r=await fetch(base+path,{method:data?'POST':'GET',headers:{
 ...(token?{authorization:'Bearer '+token}:{}),...(!form?{'content-type':'application/json'}:{})},
 body:data?(form?data:JSON.stringify(data)):undefined,signal:AbortSignal.timeout(345000)});
 if(status)assert.equal(r.status,status,path);else assert.ok(r.ok,path+' HTTP '+r.status);
 if(r.headers.get('content-type')?.includes('image/'))return (await r.arrayBuffer()).byteLength;
 return r.json();
}
async function reconcile(token){
 const {tasks}=await api('overview',token);
 const all=await api('tasks',token);
 assert.equal(tasks.total,all.length);
 for(const group of ['today','overdue','pending'])assert.equal(tasks[group],(await api('tasks?group='+group,token)).length);
 for(const e of tasks.employees)assert.equal(e.total,all.filter(t=>t.assignee===e.id).length);
}
async function main(){
 const tokens=[];
 try{
  for(const i of [1,2,3,4])tokens.push((await api('auth/login',null,{email:emails[i],password})).token);
  const [owner,staff,colleague,otherOwner]=tokens;
  const assignee=(await api('me/store',staff)).user.id;
  for(const kind of ['keyboard','phone']){
   const phone=kind==='phone',now=Date.now();
   const task=await api('tasks',owner,{device:(phone?'Điện thoại':'Bàn phím')+' · nghiệm thu mốc 5',kind,assignee,
     priority:'normal',scheduled:new Date(now-120000).toISOString(),due:new Date(now-60000).toISOString()});
   const path='tasks/'+task.id;
   for(const token of [colleague,otherOwner])await api(path,token,null,404);
   const week=new Date(now+7*3600000);
   week.setUTCDate(week.getUTCDate()-(week.getUTCDay()+6)%7);
   assert.ok((await api('tasks?week='+week.toISOString().slice(0,10),staff)).some(t=>t.id===task.id));
   assert.ok((await api('notifications',staff)).items.some(n=>n.task===task.id && n.kind==='assigned'));
   const rounds=phone?1:2;
   for(let i=1;i<=rounds;i++){
    const {roundId}=await api(path,staff);
    await api(path+'/start',staff,{roundId});
    const batch=randomUUID(),ids=[];
    for(const surface of (phone?['front','back']:['unknown'])){
      const file=phone?'../image-processing/data/'+(surface==='front'?'123k.jpeg':'394k.jpeg'):'../datasets/keyboard/derived/key-swap-pilot/images/001_original.png';
      const body=new FormData();
      body.append('image',new Blob([fs.readFileSync(file)]),file.split('/').pop());
      body.append('surface',surface);body.append('roundId',roundId);body.append('sessionId',batch);
      const result=await api(phone?'detections':'keyboard-inspections',staff,body);
      ids.push(result.scanId||result.inspectionId);
      console.log(kind,surface,result.status);
    }
    const draft=await api(path,staff);
    assert.ok(ids.every(id=>draft.results.some(r=>r.id===id && r.usable)));
    await api(path+'/actions',staff,{action:'submit',version:draft.version,roundId,imageIds:ids,conclusion:'inconclusive',note:'Đã kiểm tra ảnh minh chứng mẫu cho đồ án.'});
    const pending=await api(path,owner);
    assert.ok((await api('tasks?group=pending',owner)).some(t=>t.id===task.id));
    assert.ok((await api('tasks?group=overdue',owner)).some(t=>t.id===task.id));
    await reconcile(owner);await reconcile(staff);
    await api(path+'/actions',owner,{action:i===rounds?'approve':'rework',reason:'Đối chiếu lại ảnh bàn phím mẫu.',version:pending.version,roundId});
   }
   const final=await api(path,staff);assert.equal(final.status,'completed');assert.equal(final.submissions.length,rounds);
   assert.equal(final.submissions[0].decision,'approve');
   if(rounds===2)assert.equal(final.submissions[1].decision,'rework');
   for(const submission of final.submissions)for(const id of submission.imageIds){
     const asset=final.results.find(r=>r.id===id).image.slice(5);
     assert.ok(await api(asset,owner)>0);await api(asset,colleague,null,404);
   }
   for(const group of ['pending','overdue'])assert.ok(!(await api('tasks?group='+group,owner)).some(t=>t.id===task.id));
   await reconcile(owner);await reconcile(staff);
   console.log(kind,'completed; submissions, assets and overview verified.');
  }
 }finally{for(const token of tokens)await api('auth/logout',token,{});}
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
