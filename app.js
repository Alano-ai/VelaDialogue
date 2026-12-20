"use strict";

const $ = selector => document.querySelector(selector);
const en = new URLSearchParams(location.search).get("lang") === "en";
const label = (cn, english) => en ? english : cn;
const audio = $("#audio"), video = $("video"), film = $("#film");
const play = $("#play"), seek = $("#seek"), bars = $("#bars"), glass = $("#glass");
const tabs = [...document.querySelectorAll(".tabs button")];
const params = new URLSearchParams(location.search);
let index = Math.max(0, clips.findIndex(c => c.id === params.get("clip")));
let clip = clips[index], raf = 0, lastCue;

if (en) {
  document.documentElement.lang = "en";
  document.title = "VelaDialogue · Local Mandarin voice conversations";
  document.querySelectorAll("[data-en]").forEach(el => el.textContent = el.dataset.en);
  $("#lang").textContent = "中文";
  $("#lang").lang = "zh-CN";
  seek.setAttribute("aria-label", "Seek audio");
}
function updateLanguageLink() {
  const target = new URL(location.href);
  if (en) target.searchParams.delete("lang");
  else target.searchParams.set("lang", "en");
  $("#lang").href = target.href;
}
function clock(seconds) {
  return "0:" + String(Math.round(seconds)).padStart(2, "0");
}

function wave(progress) {
  const ctx = bars.getContext("2d");
  const w = bars.clientWidth, h = bars.clientHeight;
  if (!w || !h) return;
  const density = Math.min(2, window.devicePixelRatio || 1);
  if (bars.width !== Math.round(w*density) || bars.height !== Math.round(h*density)) {
    bars.width = Math.round(w*density);
    bars.height = Math.round(h*density);
  }
  ctx.setTransform(density,0,0,density,0,0);
  ctx.clearRect(0,0,w,h);
  const count = Math.min(clip.peaks.length, Math.floor(w/4));
  ctx.lineWidth = Math.max(2, w/count*.55);
  ctx.lineCap = "round";
  for (let i=0; i<count; i++) {
    const start = Math.floor(i*clip.peaks.length/count);
    const end = Math.floor((i+1)*clip.peaks.length/count);
    const peak = Math.max(...clip.peaks.slice(start,end));
    const x = (i+.5)*w/count;
    const height = Math.max(.4,peak*.0046*h);
    const assistant = clip.cues.some(c => c[2] === 1 && c[0] <= x/w*clip.duration && c[1] > x/w*clip.duration);
    ctx.strokeStyle = x/w < progress ? "#93ffed" : (assistant ? "#a791df" : "#608daa");
    ctx.beginPath();
    ctx.moveTo(x,h/2-height);
    ctx.lineTo(x,h/2+height);
    ctx.stroke();
  }
}
function paint() {
  const t = audio.currentTime || 0;
  const fraction = Math.min(1,t/clip.duration);
  const cue = clip.cues.find(c => t>=c[0] && t<c[1]);
  const active = !audio.paused && !audio.ended;
  const state = active ? (cue || "gap") : (audio.ended ? "end" : "idle");
  if (state !== lastCue) {
    lastCue = state;
    play.classList.toggle("on", active);
    play.setAttribute("aria-label", active ? label("暂停","Pause") : label("播放","Play"));
    const current = active && cue;
    glass.dataset.mode = current ? cue[2] : "";
    $("#who").textContent = current ? ["RYAN","SERENA","VELA"][cue[2]] : "0"+(index+1)+" / 04";
    $("#line").textContent = current ? cue[en ? 4 : 3] : (active ? "·  ·  ·" : clip.title[Number(en)]);
  }
  glass.style.setProperty("--amp",active ? 1+(clip.peaks[Math.floor(fraction*clip.peaks.length)] || 0)/1150 : 1);
  seek.value = t;
  $("#stamp").textContent = clock(t)+" / "+clock(clip.duration);
  wave(fraction);
  cancelAnimationFrame(raf);
  if (active) raf = requestAnimationFrame(paint);
}
function failed() {
  $("#line").textContent = label("播放失败，请下载音频重试。","Playback failed. Try downloading the clip.");
}
function start() {
  video.pause();
  audio.play().catch(err => { if (err.name !== "AbortError") failed(); });
}
function choose(i, user) {
  const resume = !audio.paused;
  audio.pause();
  index = i;
  clip = clips[i];
  tabs.forEach((el,n) => el.setAttribute("aria-pressed", String(n===i)));
  seek.max = clip.duration;
  audio.src = $("#mp3").href = "media/"+clip.id+".mp3";
  lastCue = null;
  paint();
  if (user) {
    const target = new URL(location.href);
    target.searchParams.set("clip",clip.id);
    target.hash = "listen";
    history.replaceState(null,"",target);
  }
  updateLanguageLink();
  if (resume) start();
}
tabs.forEach((el,i)=>el.addEventListener("click",()=>choose(i,true)));
play.addEventListener("click",()=>audio.paused ? start() : audio.pause());
seek.addEventListener("input",()=>{ audio.currentTime = Number(seek.value); paint(); });
["playing","pause","ended","seeked"].forEach(event=>audio.addEventListener(event,paint));
audio.addEventListener("error",failed);
new ResizeObserver(paint).observe(bars);
choose(index,false);

function showVideo(autoplay) {
  audio.pause();
  if (!film.open) film.showModal();
  if (autoplay) video.play().catch(()=>{ /* Keep native controls available. */ });
}
$("#watch").addEventListener("click",event=>{
  if (typeof film.showModal !== "function") return;
  event.preventDefault();
  showVideo(true);
});
film.addEventListener("close",()=>{
  video.pause();
  if (location.hash === "#film") history.replaceState(null,"",location.pathname+location.search);
});
film.addEventListener("click",event=>{
  if (event.target === film && !film.matches(":hover")) film.close();
});
if (location.hash === "#film" && typeof film.showModal === "function") showVideo(false);
