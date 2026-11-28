import {mkdir,cp} from 'node:fs/promises';
await mkdir('dist',{recursive:true});
for(const path of ['index.html','src'])await cp(path,'dist/'+path,{recursive:true});
await cp('public','dist',{recursive:true});
console.log('Built static studio in dist/');
