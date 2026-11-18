import React,{useEffect,useState} from 'react'
const h=React.createElement
export default function WorkspaceSettings({path,api,state,onSaved}){
 const [months,setMonths]=useState('12'),[dfd,setDfd]=useState(false),[ready,setReady]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('')
 useEffect(()=>{setReady(false);setNotice('');setError('')},[path])
 useEffect(()=>{if(!ready&&state?.settings){setMonths(String(state.settings.history_months));setDfd(state.settings.code_dfd);setReady(true)}},[ready,state?.settings])
 const locked=busy||!!state?.active||!!(state?.candidate_job_id&&state.phase!=='completed')
 async function save(){
  setBusy(true);setError('');setNotice('')
  try{
   const count=Number(months)
   if(!Number.isInteger(count)||count<1||count>120)throw new Error('Choose a whole number from 1 to 120 months.')
   const settings=await api(path+'/updates',{action:'settings',history_months:count,code_dfd:dfd})
   onSaved(settings);setNotice('Settings saved. Run Update now to apply the history period and extract enabled code flows. Existing snapshots are preserved.')
  }catch(e){setError(e.message)}finally{setBusy(false)}
 }
 return h('section',{'aria-label':'Workspace analysis settings'},h('h3',null,'Workspace settings'),
  h('p',{className:'quiet'},'Choose what this workspace analyzes. These settings also apply to scheduled updates.'),
  h('label',null,'Git history period (months)',h('input',{type:'number',min:1,max:120,step:1,value:months,disabled:locked||!ready,onChange:e=>setMonths(e.target.value),'aria-label':'Git history period (months)'})),
  h('p',{className:'quiet'},'Default: 12 months. Changing the period rebuilds the activity graph on the next update, including older work when expanded. Knowledge concentration keeps its separate six-month window.'),
  h('label',{className:'inlinecheck'},h('input',{type:'checkbox',checked:dfd,disabled:locked||!ready,onChange:e=>setDfd(e.target.checked)}),'Extract data-flow diagrams from code'),
  h('p',{className:'quiet'},'Analyze each repository, then reconcile flows across the solution. Turning this off hides DFD access for the solution mate and stops future extraction; saved evidence is retained.'),
  state?.settings?.pending_history_change&&h('p',{role:'status'},'Published activity still covers '+state.settings.analyzed_history_months+' months. Update now to apply the saved period.'),
  locked&&h('p',{className:'quiet'},'Settings are locked until the current update is completed. Resume it if interrupted.'),
  error&&h('p',{className:'error',role:'alert'},error),notice&&h('p',{role:'status'},notice),
  h('button',{type:'button',className:'btn',disabled:locked||!ready,onClick:save},busy?'Saving…':'Save workspace settings'))
}
