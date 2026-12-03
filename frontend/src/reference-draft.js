// Bounded File persistence. The shared client validator is supplied by the host.
async function transaction(mode,action){
  return await new Promise((resolve,reject)=>{
    let database,tx,value;const request=indexedDB.open('unflat-reference-draft',1);
    const timer=setTimeout(()=>{try{tx?.abort();}catch{}database?.close();reject(new Error('Reference storage exceeded its allowance.'));},5000);
    const fail=()=>{clearTimeout(timer);database?.close();reject(new Error('Reference files could not be saved in this browser.'));};
    request.onupgradeneeded=()=>request.result.createObjectStore('draft');request.onerror=fail;request.onblocked=fail;
    request.onsuccess=()=>{
      database=request.result;tx=database.transaction('draft',mode);tx.onerror=fail;tx.onabort=fail;
      const operation=action(tx.objectStore('draft'));operation.onsuccess=()=>{value=operation.result;};
      tx.oncomplete=()=>{clearTimeout(timer);database.close();resolve(value);};
    };
  });
}
export async function saveReferences(files,validate){
  validate(files);await transaction('readwrite',store=>store.put(files.map(file=>({blob:file,name:file.name,type:file.type,lastModified:file.lastModified})),'active'));
}
export async function restoreReferences(validate){
  const records=await transaction('readonly',store=>store.get('active'))||[];
  const files=records.map(record=>new File([record.blob],record.name,{type:record.type,lastModified:record.lastModified}));
  validate(files);return files;
}
