/* Shared OCR preview and searchable record screens. The preview does not save documents. */
const RecordCenter = (() => {
  const configs={
    discharge:{title:'Discharge summaries',singular:'discharge summary',type:'discharge_summary',ep:'/discharge-summaries',fields:[['hospital_name','Hospital'],['doctor_name','Doctor'],['admission_date','Admission date','date'],['discharge_date','Discharge date','date'],['diagnosis','Diagnosis'],['treatment_summary','Treatment summary / reviewed transcription','area'],['medications_on_discharge','Medicines at discharge','area'],['follow_up_instructions','Follow-up instructions','area'],['follow_up_date','Follow-up date','date']],name:r=>r.diagnosis||'Discharge summary',sub:r=>[r.hospital_name,r.doctor_name,r.discharge_date],details:r=>[r.treatment_summary,r.medications_on_discharge,r.follow_up_instructions]},
    reports:{title:'Medical reports',singular:'report',type:'medical_report',ep:'/medical-reports',fields:[['report_type','Report type*'],['title','Title*'],['report_date','Report date','date'],['lab_name','Lab'],['findings','Findings / reviewed transcription','area'],['summary','Summary','area']],name:r=>r.title,sub:r=>[r.report_type,r.lab_name,r.report_date],details:r=>[r.findings,r.summary]},
    documents:{title:'Documents',singular:'document',type:'other',ep:'/documents',fields:[],name:r=>r.original_filename,sub:r=>[r.document_type?.replace(/_/g,' '),Math.max(1,Math.round(r.size_bytes/1024))+' KB',new Date(r.created_at).toLocaleDateString()],details:r=>[r.description,r.uploaded_by_name&&'Uploaded by: '+r.uploaded_by_name]}
  };
  function formValues(kind,result){
    const f=result.form||{},e=result.entities||{},text=result.text||'';
    if(kind==='prescriptions')return {...f,notes:text};
    if(kind==='discharge')return {hospital_name:f.hospital_name,doctor_name:f.doctor_name,diagnosis:f.diagnosis,treatment_summary:text,medications_on_discharge:(e.medicine_lines||[]).join('\n'),follow_up_instructions:(e.follow_up_details||[]).join('\n')};
    if(kind==='reports')return {findings:text};
    return {};
  }
  const autoFields=new WeakMap();
  function resetOCR(form,result){
    for(const [key,value] of Object.entries(autoFields.get(form)||{}))if(form.elements[key]?.value===value)form.elements[key].value='';
    autoFields.delete(form);if(result)result.textContent='';
  }
  const markup=(r,esc)=>'<div class="record-ocr-preview"><b>OCR preview · '+esc(r.method||'Text recognition')+'</b><p class="note">Review the extracted text against the original. Dates, names and test values may be incorrect or missing. PDF recognition is limited to the first 10 pages.</p><pre>'+esc(r.text||'No readable text')+'</pre></div>';
  async function preview({form,button,result,kind,patientId,api,esc,toast}){
    const file=form.elements.file?.files[0];
    if(!file){toast('Choose a PDF or image first.',1);return;}
    if(!confirm('Read this medical file? OCR may use the configured AI provider. Nothing will be saved until you click Save.'))return;
    const submit=form.querySelector('button[type=submit],button.pri');button.disabled=true;if(submit)submit.disabled=true;
    result.textContent='Reading document…';
    try{
      const fd=new FormData();fd.append('file',file);fd.append('patient_id',patientId);fd.append('document_type',configs[kind]?.type||'prescription');
      const r=await api('/ai/documents/preview',{method:'POST',body:fd,timeout:180000});
      if(!form.isConnected||form.elements.file.files[0]!==file)return;
      const values=formValues(kind,r),applied=autoFields.get(form)||{};
      for(const [key,value] of Object.entries(values))if(typeof value==='string'&&value&&form.elements[key]&&!form.elements[key].value){form.elements[key].value=value;applied[key]=value;}
      autoFields.set(form,applied);
      result.innerHTML=markup(r,esc);toast('OCR complete. Check and edit details before saving.');
    }catch(e){if(form.isConnected)result.textContent=e.message;toast(e.message,1);}
    finally{button.disabled=false;if(submit)submit.disabled=false;}
  }
  async function readSaved(id,api,esc,showHtml,toast,isCurrent=()=>true){
    if(!confirm('Read text from this saved medical file? OCR may use the configured AI provider.'))return;
    toast('Reading document…');
    try{const r=await api('/ai/documents/'+id+'/read',{method:'POST',timeout:180000});if(isCurrent())showHtml('Extracted document text',markup(r,esc));}catch(e){toast(e.message,1);}
  }
  async function render(kind,ctx){
    const {main,api,esc,toast,patientId,staff,fld,viewDoc,explain,showHtml,refresh,isCurrent,attach}=ctx,c=configs[kind],docs=kind==='documents';
    const rows=await api(c.ep+'?patient_id='+patientId);
    if(!isCurrent())return;
    main.innerHTML='<section class="record-center"><header class="record-heading"><div><h2>'+c.title+'</h2><p class="note">Upload and organise '+c.title.toLowerCase()+'. Read text from PDF files or photos before saving.</p></div><span class="record-count">'+rows.length+' saved</span></header><details class="record-panel record-add"><summary>'+(kind==='discharge'?'':'+ ')+'Add / upload '+c.singular+'</summary><form id="record-form" class="record-form"><label class="record-upload">Choose PDF or image'+(docs?' *':' (optional)')+'<input name="file" type="file" accept=".pdf,.jpg,.jpeg,.png,.webp" '+(docs?'required':'')+'><small>PDF · JPG · PNG · WebP</small></label><button type="button" class="record-ocr-button" id="record-ocr">Scan text (OCR)</button><div id="record-ocr-result" class="record-wide" role="status"></div>'+ (docs?'<label>Document type<select name="document_type"><option value="other">Other document</option><option value="prescription">Prescription</option><option value="discharge_summary">Discharge summary</option><option value="medical_report">Medical report</option></select></label>':c.fields.map(f=>fld(f)).join(''))+'<label class="record-wide">Purpose of upload '+(staff?'*':'(optional)')+'<input name="description" placeholder="Why is this file being added?" '+(docs&&staff?'required':'')+'></label><button type="submit" class="pri record-wide">Save '+c.singular+'</button></form></details><section class="record-panel"><div class="record-heading"><h3>Saved '+c.title.toLowerCase()+'</h3><input type="search" id="record-filter" placeholder="Search records…" aria-label="Search records"></div><div class="record-grid" id="record-list"></div></section></section>';
    const root=main.querySelector('.record-center'),el=s=>root.querySelector(s),form=el('#record-form'),result=el('#record-ocr-result'),button=el('#record-ocr');
    el('#record-ocr').onclick=()=>preview({form,button,result,kind,patientId,api,esc,toast});
    form.elements.file.onchange=()=>resetOCR(form,result);
    const draw=()=>{
      const term=el('#record-filter').value.toLowerCase().trim();
      el('#record-list').innerHTML=rows.filter(r=>[c.name(r),...c.sub(r),...c.details(r)].some(x=>String(x||'').toLowerCase().includes(term))).map(r=>{
        const docId=docs?r.id:r.document_id;
        return '<article class="record-card"><div class="record-title"><b>'+esc(c.name(r))+'</b><span class="record-tag">'+(docId?'File attached':'Manual record')+'</span></div><small>'+esc(c.sub(r).filter(Boolean).join(' · '))+'</small>'+c.details(r).filter(Boolean).map(x=>'<p class="record-snippet">'+esc(x)+'</p>').join('')+'<div class="record-actions">'+(docId?'<button type="button" data-view="'+docId+'">View / download</button><button type="button" data-ocr="'+docId+'">Read text (OCR)</button>':'<label class="attach">Attach file<input type="file" data-attach="'+r.id+'" hidden accept=".pdf,.jpg,.jpeg,.png,.webp"></label>')+(!docs?'<button type="button" data-explain="'+r.id+'">Explain simply</button>':'')+'<button type="button" class="del" data-delete="'+r.id+'">Delete</button></div></article>';
      }).join('')||'<p class="empty">No matching records. Add a file or enter details manually.</p>';
      el('#record-list').querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>viewDoc(+b.dataset.view));
      el('#record-list').querySelectorAll('[data-ocr]').forEach(b=>b.onclick=()=>readSaved(+b.dataset.ocr,api,esc,showHtml,toast,()=>root.isConnected&&isCurrent()));
      el('#record-list').querySelectorAll('[data-explain]').forEach(b=>b.onclick=()=>explain(kind,+b.dataset.explain));
      el('#record-list').querySelectorAll('[data-attach]').forEach(b=>b.onchange=()=>attach(kind,+b.dataset.attach,b));
      el('#record-list').querySelectorAll('[data-delete]').forEach(b=>b.onclick=async()=>{if(!confirm('Delete this record?'))return;b.disabled=true;try{await api(c.ep+'/'+b.dataset.delete,{method:'DELETE'});if(isCurrent())refresh();toast('Deleted');}catch(e){toast(e.message,1);b.disabled=false;}});
    };
    el('#record-filter').oninput=draw;draw();
    form.onsubmit=async e=>{
      e.preventDefault();const submit=form.querySelector('button[type=submit]');if(submit.disabled)return;const data=new FormData(form),file=data.get('file'),description=String(data.get('description')||'').trim();let newDoc=null;
      if(file?.size&&staff&&!description){toast('Enter the purpose of upload.',1);return;}
      submit.disabled=true;button.disabled=true;
      try{
        if(file?.size){const fd=new FormData();fd.append('file',file);fd.append('patient_id',patientId);fd.append('document_type',docs?data.get('document_type'):c.type);fd.append('description',description);newDoc=(await api('/documents',{method:'POST',body:fd})).id;}
        if(!docs){const body={patient_id:patientId};for(const [key,value] of data)if(key!=='file'&&key!=='description'&&value!=='')body[key]=value;if(newDoc)body.document_id=newDoc;await api(c.ep,{method:'POST',json:body});}
        toast('Saved');if(isCurrent())refresh();
      }catch(e){if(newDoc&&!docs)await api('/documents/'+newDoc,{method:'DELETE'}).catch(()=>{});toast(e.message,1);}
      finally{submit.disabled=false;button.disabled=false;}
    };
  }
  return {render,preview,readSaved,formValues,markup,resetOCR};
})();
