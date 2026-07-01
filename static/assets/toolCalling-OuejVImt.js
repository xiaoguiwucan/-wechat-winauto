import{l as a}from"./index-s_A5r9kM.js";const l=()=>a.get("/tools/api/tool-calling/tools").then(t=>{const r=t?.data;return Array.isArray(r)?r:Array.isArray(r?.data)?r.data:[]});export{l as g};
