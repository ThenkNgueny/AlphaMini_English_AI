(() => {
 "use strict";
 const text=document.getElementById("homeListeningTextCount"),audio=document.getElementById("homeListeningAudioCount");
 if(!text||!audio)return;
 fetch("/api/robot/listening/transcripts?page=1&page_size=1",{cache:"no-store",credentials:"same-origin"})
 .then(r=>{if(!r.ok)throw Error("unavailable");return r.json()})
 .then(d=>{if(!Number.isInteger(d.total)||!Number.isInteger(d.audio_binary_count))throw Error("invalid");text.textContent=d.total.toLocaleString("vi-VN");audio.textContent=d.audio_binary_count.toLocaleString("vi-VN");})
 .catch(()=>{text.textContent="Chưa xem được";audio.textContent="Chưa xem được";});
})();
