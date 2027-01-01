(()=>{
'use strict';
const button=document.getElementById('amPronunciationOpen');
const dialog=document.getElementById('amPronunciationDialog');
const frame=document.getElementById('amPronunciationFrame');
if(!button||!dialog||!frame)return;
const single=/^[a-zA-Z]+(?:'[a-zA-Z]+)?$/;
const lexicalIntents=['GET_WORD_ENTRY','GET_WORD_MEANING','GET_WORD_PRONUNCIATION'];
const baseTitle='Kiểm tra phát âm';
let opener=button,selectedTarget='';
function practiceText(value){
 const text=String(value||'').replace(/[‘’]/g,"'").replace(/[“”"]/g,'').trim();
 if(!text||text.length>800||!/^[a-zA-Z' .,!?:;()\r\n\t-]+$/.test(text))return '';
 const words=text.replace(/[.,!?;:()\r\n\t-]+/g,' ').split(/\s+/).filter(Boolean);
 return words.length>=1&&words.length<=80&&words.every(w=>w.length<=35&&single.test(w))?text:'';
}
function lexicalTarget(content,meta={}){
 if(meta?.error==='no_recovery_evidence')return '';
 const text=String(content||'');
 let target=lexicalIntents.includes(meta?.intent)&&typeof meta?.entities?.word==='string'?meta.entities.word:'';
 if(!target&&/\*\*Phiên âm (?:Anh-Mỹ|từ bảng từ vựng)/i.test(text)){
   target=text.match(/^\s*\*\*([a-zA-Z][a-zA-Z' -]{0,75})\*\*\s*(?:\r?\n|$)/)?.[1]||'';
 }
 if(!target||!/^\s*[a-zA-Z]+(?:'[a-zA-Z]+)?(?:[ -]+[a-zA-Z]+(?:'[a-zA-Z]+)?)*\s*$/.test(target))return '';
 return target.toLowerCase().trim().replace(/\s+/g,' ')
}
function wordsForAnswer(content,meta={}){
 const target=lexicalTarget(content,meta);
 return [...new Set(target.split(/[\s-]+/))].filter(w=>w.length<=35&&single.test(w)).slice(0,12)
}
function open(word,source){
 if(dialog.open)return;
 opener=source||button;
 const text=practiceText(word);
 const titleEl=document.getElementById('amPronunciationTitle');
 if(titleEl){
  const shortText=text.length>28?text.slice(0,27)+'…':text;
  titleEl.textContent=text?baseTitle+' · '+shortText:baseTitle;
 }
 const theme=document.documentElement.dataset.theme==='dark'?'dark':'light';
 const qs=new URLSearchParams({embed:'1',theme});
 if(text)qs.set('word',text);
 frame.src='/pronunciation?'+qs.toString();
 dialog.showModal()
}
function attach(container,content,meta){
 if(!container)return;
 // User may select an English passage from any answer, but we never guess
 // a target from arbitrary citations or explanatory prose.
 container.dataset.amPracticeSource='1';
 if(container.querySelector('[data-am-vocab-practice]'))return;
 const words=wordsForAnswer(content,meta);if(!words.length)return;
 const wrap=document.createElement('div');wrap.dataset.amVocabPractice='1';wrap.className='am-vocab-practice';
 const label=document.createElement('span');label.textContent='Luyện phát âm:';wrap.append(label);
 const target=lexicalTarget(content,meta);
 if(words.length>1&&practiceText(target)){const b=document.createElement('button');b.type='button';b.className='am-vocab-practice-button';b.textContent='Đọc cả cụm: '+target;b.addEventListener('click',()=>open(target,b));wrap.append(b)}
 for(const word of words){const b=document.createElement('button');b.type='button';b.className='am-vocab-practice-button';b.textContent='Đọc thử '+word;b.setAttribute('aria-label','Kiểm tra phát âm từ '+word+' bằng micro máy tính');b.addEventListener('click',()=>open(word,b));wrap.append(b)}
 container.append(wrap)
}
function sourceOf(node){const el=node?.nodeType===1?node:node?.parentElement;return el?.closest('[data-am-practice-source]')||null}
function currentSelection(){
 const selection=window.getSelection?.();
 if(!selection||selection.isCollapsed)return '';
 const source=sourceOf(selection.anchorNode);
 if(!source||sourceOf(selection.focusNode)!==source)return '';
 return practiceText(selection.toString())
}
function selectionChanged(){
 const text=currentSelection();
 button.title=text?'Luyện đoạn tiếng Anh đã chọn':baseTitle+' · Có thể bôi đen câu tiếng Anh trong câu trả lời';
 button.setAttribute('aria-label',text?'Luyện đoạn đã chọn':baseTitle);
 button.classList.toggle('am-practice-selection',!!text)
}
document.addEventListener('selectionchange',selectionChanged);
button.addEventListener('pointerdown',()=>{selectedTarget=currentSelection()});
button.addEventListener('click',()=>{
 const input=document.getElementById('chatInput')||document.getElementById('question');
 const text=currentSelection()||selectedTarget||input?.value||'';
 selectedTarget='';open(text,button)
});
document.getElementById('amPronunciationClose').addEventListener('click',()=>dialog.close());
dialog.addEventListener('close',()=>{frame.src='about:blank';(opener?.isConnected?opener:button).focus()});
window.AlphaMiniPronunciation={attach,wordsForAnswer,practiceText};
})();