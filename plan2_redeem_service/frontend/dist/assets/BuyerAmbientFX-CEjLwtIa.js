import{r as I,j as z}from"./vendor-react-DZOJmALj.js";const Se=`
attribute vec2 aPosition;
varying vec2 vScreenUV;
void main() {
  vScreenUV = vec2(aPosition.x * 0.5 + 0.5, 0.5 - aPosition.y * 0.5);
  gl_Position = vec4(aPosition, 0.0, 1.0);
}
`,be=`
precision highp float;

uniform sampler2D uTexture;
uniform vec2 uResolution;
uniform vec2 uMediaSize;
uniform vec2 uObjectPos;
uniform vec2 uParallax;
uniform float uTime;
uniform float uMediaKind;

varying vec2 vScreenUV;

vec2 hash22(vec2 point) {
  point = vec2(
    dot(point, vec2(127.1, 311.7)),
    dot(point, vec2(269.5, 183.3))
  );
  return -1.0 + 2.0 * fract(sin(point) * 43758.5453123);
}

float perlinNoise(vec2 point) {
  vec2 cell = floor(point);
  vec2 local = fract(point);
  vec2 curve = local * local * local * (local * (local * 6.0 - 15.0) + 10.0);

  float cornerA = dot(hash22(cell + vec2(0.0, 0.0)), local - vec2(0.0, 0.0));
  float cornerB = dot(hash22(cell + vec2(1.0, 0.0)), local - vec2(1.0, 0.0));
  float cornerC = dot(hash22(cell + vec2(0.0, 1.0)), local - vec2(0.0, 1.0));
  float cornerD = dot(hash22(cell + vec2(1.0, 1.0)), local - vec2(1.0, 1.0));

  return mix(mix(cornerA, cornerB, curve.x), mix(cornerC, cornerD, curve.x), curve.y);
}

float rotatedEllipseDist(vec2 point, vec2 center, vec2 radii, float angle) {
  vec2 delta = point - center;
  float cs = cos(angle);
  float sn = sin(angle);
  vec2 rot = vec2(delta.x * cs - delta.y * sn, delta.x * sn + delta.y * cs);
  return length(rot / radii);
}

float softBlob(vec2 point, vec2 center, vec2 radii, float angle) {
  float dist = rotatedEllipseDist(point, center, radii, angle);
  return 1.0 - smoothstep(0.32, 1.0, dist);
}

float hardLockZone(vec2 point, vec2 center, vec2 radii, float angle, float feather) {
  float dist = rotatedEllipseDist(point, center, radii, angle);
  return 1.0 - smoothstep(1.0, 1.0 + feather, dist);
}

void main() {
  vec2 safeRes = max(uResolution, vec2(1.0));
  vec2 safeMedia = max(uMediaSize, vec2(1.0));

  vec2 centeredUV = (vScreenUV - 0.5) / 1.018 + 0.5;
  vec2 parallaxScreenUV = centeredUV - (uParallax / safeRes);

  float viewAspect = safeRes.x / safeRes.y;
  float mediaAspect = safeMedia.x / safeMedia.y;
  vec2 coverScale = vec2(1.0, 1.0);
  if (viewAspect > mediaAspect) {
    coverScale.y = mediaAspect / viewAspect;
  } else {
    coverScale.x = viewAspect / mediaAspect;
  }

  vec2 mediaUV = (parallaxScreenUV - uObjectPos) * coverScale + uObjectPos;

  vec2 portraitUV = mediaUV;
  if (uMediaKind > 0.5) {
    portraitUV = vec2(0.22 + mediaUV.x * 0.625, mediaUV.y);
  }

  float faceCoreLock = hardLockZone(portraitUV, vec2(0.540, 0.392), vec2(0.154, 0.194), -0.12, 0.34);
  float crownLock = hardLockZone(portraitUV, vec2(0.558, 0.158), vec2(0.140, 0.120), -0.06, 0.30);
  float neckChestLock = hardLockZone(portraitUV, vec2(0.538, 0.652), vec2(0.144, 0.158), 0.0, 0.30);
  float handLock = hardLockZone(portraitUV, vec2(0.655, 0.820), vec2(0.155, 0.145), 0.12, 0.26);
  float leftEarLock = hardLockZone(portraitUV, vec2(0.322, 0.295), vec2(0.062, 0.044), 0.10, 0.32);
  float rightEarLock = hardLockZone(portraitUV, vec2(0.736, 0.435), vec2(0.035, 0.032), 0.12, 0.30);

  float totalLock = max(
    max(faceCoreLock, crownLock),
    max(max(neckChestLock, handLock), max(leftEarLock, rightEarLock))
  );
  float safeFactor = clamp(1.0 - totalLock, 0.0, 1.0);

  float rightHairMid = softBlob(portraitUV, vec2(0.802, 0.455), vec2(0.158, 0.240), -0.18)
    * smoothstep(0.640, 0.845, portraitUV.x);
  float rightRibbonBow = softBlob(portraitUV, vec2(0.812, 0.235), vec2(0.142, 0.155), -0.22)
    * 0.95;
  float rightRibbonStreamer = softBlob(portraitUV, vec2(0.856, 0.585), vec2(0.145, 0.195), -0.08)
    * smoothstep(0.680, 0.860, portraitUV.x);
  float rightHairTail = softBlob(portraitUV, vec2(0.880, 0.798), vec2(0.165, 0.145), 0.14)
    * smoothstep(0.720, 0.885, portraitUV.x);
  float leftHairFall = softBlob(portraitUV, vec2(0.345, 0.515), vec2(0.098, 0.185), 0.14)
    * smoothstep(0.305, 0.545, portraitUV.y)
    * 0.94;
  float leftOuterLocks = softBlob(portraitUV, vec2(0.298, 0.468), vec2(0.068, 0.145), 0.10)
    * 0.86;
  float leftSideburnWisp = softBlob(portraitUV, vec2(0.382, 0.438), vec2(0.052, 0.105), 0.08)
    * smoothstep(0.340, 0.500, portraitUV.y)
    * 0.78;

  float hairMask = clamp(
    max(
      max(max(rightHairMid, rightRibbonBow), max(rightRibbonStreamer, rightHairTail)),
      max(leftHairFall, max(leftOuterLocks, leftSideburnWisp))
    ),
    0.0,
    1.0
  );

  float windWeight = hairMask * safeFactor;

  float phaseFlow = portraitUV.x * 4.8 - portraitUV.y * 2.6;
  float primarySway = sin(uTime * 1.40 + phaseFlow);
  float secondarySway = sin(uTime * 1.82 + phaseFlow * 1.35 + 1.2);
  float macroNoiseX = perlinNoise(vec2(portraitUV.x * 3.2 - uTime * 0.26, portraitUV.y * 2.8 + uTime * 0.19));
  float macroNoiseY = perlinNoise(vec2(portraitUV.x * 2.7 + uTime * 0.21 + 5.3, portraitUV.y * 3.1 - uTime * 0.18));

  vec2 macroSwayPx = vec2(
    primarySway * 2.08 + secondarySway * 0.78 + macroNoiseX * 1.29,
    sin(uTime * 1.25 + phaseFlow * 0.88 + 0.7) * 0.81 + macroNoiseY * 0.73
  );

  float strandPhase = portraitUV.x * 15.6 + portraitUV.y * 6.4;
  float fineWaveA = sin(uTime * 2.45 + strandPhase);
  float fineWaveB = cos(uTime * 3.10 - portraitUV.x * 21.0 + portraitUV.y * 9.2);
  float fineNoise = perlinNoise(vec2(portraitUV.x * 10.5 - uTime * 0.44, portraitUV.y * 8.8 + uTime * 0.34));
  vec2 fineStrandPx = vec2(
    fineWaveA * 0.62 + fineNoise * 0.54,
    fineWaveB * 0.34 + fineNoise * 0.28
  ) * (0.55 + 0.45 * smoothstep(0.22, 0.75, hairMask));

  vec2 swayPx = (macroSwayPx + fineStrandPx) * windWeight;

  float swayMag = length(swayPx);
  if (swayMag > 3.8) {
    swayPx = (swayPx / swayMag) * 3.8;
  }

  vec2 pxToMediaUV = coverScale / safeRes;
  vec2 displacedUV = clamp(mediaUV - swayPx * pxToMediaUV, vec2(0.001), vec2(0.999));

  vec4 baseColor = texture2D(uTexture, displacedUV);
  float crestWave = smoothstep(
    0.38,
    0.96,
    0.5 + 0.5 * sin(uTime * 1.65 + phaseFlow * 1.2 + fineWaveA * 0.65)
  );
  float luminance = dot(baseColor.rgb, vec3(0.299, 0.587, 0.114));
  float highlightMask = smoothstep(0.34, 0.88, luminance);
  float shimmerStrength = windWeight * crestWave * highlightMask * 0.082;
  vec3 paleLilacGlow = vec3(0.99, 0.84, 1.00);
  vec3 finalRgb = clamp(
    mix(baseColor.rgb, max(baseColor.rgb, paleLilacGlow), shimmerStrength)
      + paleLilacGlow * (shimmerStrength * 0.34),
    0.0,
    1.0
  );

  gl_FragColor = vec4(finalRgb, baseColor.a);
}
`,me={rose:["#FFE4F0","#FFB7D5","#F58FB9"],blush:["#FFE4F0","#FFC8E2","#FFB7D5"],orchid:["#FFE4F0","#F3A8FF","#DF88F7"],dawn:["#FFC8E2","#FFB7D5","#F3A8FF"]},X=["rose","blush","orchid","dawn"],O=84,M=22;function pe(i,n){const o=n*.72;i.beginPath(),i.moveTo(0,n),i.bezierCurveTo(-o*1.12,n*.42,-o*1.18,-n*.56,-o*.24,-n),i.lineTo(0,-n*.72),i.lineTo(o*.24,-n),i.bezierCurveTo(o*1.18,-n*.56,o*1.12,n*.42,0,n),i.closePath()}function Ue(){const i={},n=["far","near"],o=O/2;for(const c of X){const[x,T,g]=me[c];for(const h of n){const d=document.createElement("canvas");d.width=O,d.height=O;const l=d.getContext("2d");if(!l)continue;l.save(),h==="near"&&"filter"in l&&(l.filter="blur(1.5px)"),l.translate(o,o),l.shadowColor="rgba(235, 128, 186, 0.28)",l.shadowBlur=h==="near"?6:3.5;const b=l.createLinearGradient(-M*.4,-M,M*.45,M);b.addColorStop(0,x),b.addColorStop(.52,T),b.addColorStop(1,g),pe(l,M),l.fillStyle=b,l.fill(),l.shadowBlur=0,l.lineWidth=h==="near"?1.45:1.2,l.strokeStyle="rgba(255, 246, 252, 0.78)",l.stroke(),l.beginPath(),l.moveTo(0,M*.72),l.quadraticCurveTo(M*.06,0,0,-M*.46),l.lineWidth=.9,l.strokeStyle="rgba(255, 255, 255, 0.45)",l.stroke(),l.restore(),i[`${c}_${h}`]=d}}return i}function fe(i,n){const o=i<768,c=o?14:28,x=o?3:5,T=o?5:11,g=[];for(let h=0;h<c;h+=1){const d=h>=c-T,l=d?"near":"far";g.push({x:Math.random()*i,y:Math.random()*n,size:d?10.6+Math.random()*4.2:6.4+Math.random()*2.8,speedY:d?23+Math.random()*12:13+Math.random()*8,driftX:d?13+Math.random()*11:7+Math.random()*7,swayAmp:d?20+Math.random()*14:11+Math.random()*9,swayFreq:d?.62+Math.random()*.48:.42+Math.random()*.36,phase:Math.random()*Math.PI*2,rotation:Math.random()*Math.PI*2,rotSpeed:(Math.random()-.5)*(d?.95:.52),tumblePhase:Math.random()*Math.PI*2,tumbleSpeed:d?1.15+Math.random()*.85:.48+Math.random()*.38,alpha:d?.74+Math.random()*.18:.64+Math.random()*.18,kind:"petal",layer:l,depth:d?.92+Math.random()*.42:.38+Math.random()*.35,palette:X[h%X.length]})}for(let h=0;h<x;h+=1)g.push({x:Math.random()*i,y:Math.random()*n,size:2+Math.random()*2.2,speedY:7+Math.random()*9,driftX:5+Math.random()*7,swayAmp:8+Math.random()*10,swayFreq:.45+Math.random()*.45,phase:Math.random()*Math.PI*2,rotation:0,rotSpeed:0,tumblePhase:0,tumbleSpeed:0,alpha:.36+Math.random()*.28,kind:"mote",layer:"far",depth:.48+Math.random()*.45,palette:X[h%X.length]});return g}function he(i,n){if(!i)return n;const o=i.trim().toLowerCase();if(o==="left"||o==="top")return 0;if(o==="center")return .5;if(o==="right"||o==="bottom")return 1;if(o.endsWith("%")){const c=Number.parseFloat(o);if(Number.isFinite(c))return Math.max(0,Math.min(1,c/100))}return n}function Pe(i,n,o){if(!i||typeof window>"u"||typeof window.getComputedStyle!="function")return[n,o];const c=window.getComputedStyle(i).objectPosition;if(!c)return[n,o];const x=c.trim().split(/\s+/),T=he(x[0],n),g=he(x[1]??x[0],o);return[T,g]}function ue(i,n,o){const c=i.createShader(n);return c?(i.shaderSource(c,o),i.compileShader(c),i.getShaderParameter(c,i.COMPILE_STATUS)?c:(i.deleteShader(c),null)):null}function Ae({videoRef:i,posterRef:n,particleCanvasRef:o,posterUrl:c,videoFailed:x,reducedMotion:T,enableWebGL:g=!0,variant:h="hero",onWebGLStateChange:d}){const l=I.useRef(null),b=I.useRef(null),[W,U]=I.useState(!1);return I.useEffect(()=>{d==null||d(W)},[d,W]),I.useEffect(()=>{if(T){U(!1);return}const m=l.current,H=(o==null?void 0:o.current)??b.current;if(!H){U(!1);return}let r=null;const ee=s=>{const e=s.getContext("webgl",{alpha:!1,antialias:!1,depth:!1,stencil:!1,powerPreference:"default",preserveDrawingBuffer:!1})||s.getContext("experimental-webgl",{alpha:!1,antialias:!1,depth:!1,stencil:!1});if(!e||e.isContextLost())return null;const u=ue(e,e.VERTEX_SHADER,Se),a=ue(e,e.FRAGMENT_SHADER,be),t=u&&a?e.createProgram():null;if(!u||!a||!t)return t&&e.deleteProgram(t),u&&e.deleteShader(u),a&&e.deleteShader(a),null;if(e.attachShader(t,u),e.attachShader(t,a),e.linkProgram(t),!e.getProgramParameter(t,e.LINK_STATUS))return e.deleteProgram(t),e.deleteShader(u),e.deleteShader(a),null;const N=e.createBuffer();e.bindBuffer(e.ARRAY_BUFFER,N),e.bufferData(e.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,-1,1,1,-1,1,1]),e.STATIC_DRAW);const L=e.getAttribLocation(t,"aPosition");e.enableVertexAttribArray(L),e.vertexAttribPointer(L,2,e.FLOAT,!1,0,0);const F=e.createTexture();return e.bindTexture(e.TEXTURE_2D,F),e.pixelStorei(e.UNPACK_FLIP_Y_WEBGL,0),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_WRAP_S,e.CLAMP_TO_EDGE),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_WRAP_T,e.CLAMP_TO_EDGE),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_MIN_FILTER,e.LINEAR),e.texParameteri(e.TEXTURE_2D,e.TEXTURE_MAG_FILTER,e.LINEAR),e.texImage2D(e.TEXTURE_2D,0,e.RGBA,1,1,0,e.RGBA,e.UNSIGNED_BYTE,new Uint8Array([244,238,249,255])),{gl:e,program:t,vertexShader:u,fragmentShader:a,positionBuffer:N,texture:F,uTexture:e.getUniformLocation(t,"uTexture"),uResolution:e.getUniformLocation(t,"uResolution"),uMediaSize:e.getUniformLocation(t,"uMediaSize"),uObjectPos:e.getUniformLocation(t,"uObjectPos"),uParallax:e.getUniformLocation(t,"uParallax"),uTime:e.getUniformLocation(t,"uTime"),uMediaKind:e.getUniformLocation(t,"uMediaKind")}};g&&m&&(r=ee(m)),r||U(!1);const f=H.getContext("2d"),ve=Ue();let B=!1,C=!1,w=!1,D=!1,P=1920,R=1200,G=0,v=window.innerWidth,y=window.innerHeight,Y=v<768,te=h==="detail"?.56:Y?.43:.62,ae=h==="detail"?.22:Y?.14:.24,j=fe(v,y);const A={x:0,y:0},S={x:0,y:0},K=()=>{const s=h==="detail"?.56:v<768?.43:.62,e=h==="detail"?.22:v<768?.14:.24,u=i.current??(n==null?void 0:n.current)??null,[a,t]=Pe(u,s,e);te=a,ae=t},p=new Image;p.decoding="async",p.src=c,p.onload=()=>{if(B||C||!r)return;const s=i.current;!(!x&&s&&s.readyState>=2&&s.videoWidth>0&&s.videoHeight>0)&&p.naturalWidth>0&&p.naturalHeight>0&&(r.gl.bindTexture(r.gl.TEXTURE_2D,r.texture),r.gl.texImage2D(r.gl.TEXTURE_2D,0,r.gl.RGBA,r.gl.RGBA,r.gl.UNSIGNED_BYTE,p),P=p.naturalWidth,R=p.naturalHeight,G=P/R>1.3?0:1,D=!0,w=!0,U(!0))};const Z=()=>{v=Math.max(1,window.innerWidth),y=Math.max(1,window.innerHeight);const s=v<768,e=Math.min(window.devicePixelRatio||1,1.75);m&&r&&(m.width=Math.round(v*e),m.height=Math.round(y*e),r.gl.viewport(0,0,m.width,m.height)),H.width=Math.round(v*e),H.height=Math.round(y*e),f&&f.setTransform(e,0,0,e,0,0),(j.length===0||s!==Y)&&(Y=s,j=fe(v,y)),K()};Z();const re=s=>{if(s.pointerType==="touch")return;const e=(s.clientX/Math.max(1,window.innerWidth)-.5)*2,u=(s.clientY/Math.max(1,window.innerHeight)-.5)*2;A.x=Math.max(-6,Math.min(6,e*6)),A.y=Math.max(-6,Math.min(6,u*6))},oe=()=>{A.x=0,A.y=0},ie=s=>{s.preventDefault(),C=!0,w=!1,D=!1,r=null,U(!1)},ne=()=>{B||!g||!m||(C=!1,w=!1,D=!1,r=ee(m),r&&r.gl.viewport(0,0,m.width,m.height))};m&&(m.addEventListener("webglcontextlost",ie),m.addEventListener("webglcontextrestored",ne)),window.addEventListener("resize",Z),window.addEventListener("pointermove",re,{passive:!0}),window.addEventListener("pointerleave",oe);let E=0,k=performance.now();const ge=k;let le=-1,se=0;const $=()=>{!B&&!document.hidden&&E===0&&(E=window.requestAnimationFrame(xe))},xe=s=>{if(E=0,B)return;if(document.hidden){k=s;return}$();const e=Math.min(.05,Math.max(.001,(s-k)/1e3));k=s;const u=(s-ge)/1e3;if(S.x+=(A.x-S.x)*.065,S.y+=(A.y-S.y)*.065,r&&!C){const{gl:a}=r,t=i.current;if(!x&&t&&t.readyState>=2&&t.videoWidth>0&&t.videoHeight>0){const L=t.currentTime!==le,F=s-se>=32;(!w||L&&F)&&(a.bindTexture(a.TEXTURE_2D,r.texture),a.texImage2D(a.TEXTURE_2D,0,a.RGBA,a.RGBA,a.UNSIGNED_BYTE,t),le=t.currentTime,se=s,P=t.videoWidth,R=t.videoHeight,G=P/R>1.3?0:1,w||(K(),w=!0,U(!0)))}else!D&&p.complete&&p.naturalWidth>0&&p.naturalHeight>0&&(a.bindTexture(a.TEXTURE_2D,r.texture),a.texImage2D(a.TEXTURE_2D,0,a.RGBA,a.RGBA,a.UNSIGNED_BYTE,p),P=p.naturalWidth,R=p.naturalHeight,G=P/R>1.3?0:1,D=!0,w||(K(),w=!0,U(!0)));w&&(a.useProgram(r.program),a.activeTexture(a.TEXTURE0),a.bindTexture(a.TEXTURE_2D,r.texture),a.uniform1i(r.uTexture,0),a.uniform2f(r.uResolution,v,y),a.uniform2f(r.uMediaSize,P,R),a.uniform2f(r.uObjectPos,te,ae),a.uniform2f(r.uParallax,S.x,S.y),a.uniform1f(r.uTime,u),a.uniform1f(r.uMediaKind,G),a.drawArrays(a.TRIANGLES,0,6))}if(f){f.clearRect(0,0,v,y);for(let a=0;a<j.length;a+=1){const t=j[a];t.y+=t.speedY*e,t.x+=t.driftX*e,t.rotation+=t.rotSpeed*e,t.y>y+36&&(t.y=-32,t.x=Math.random()*v),t.x>v+40&&(t.x=-36);const N=Math.sin(u*t.swayFreq+t.phase)*t.swayAmp,L=t.layer==="near"?Math.cos(u*t.swayFreq*.85+t.phase)*4.5:0,F=t.x+N+S.x*t.depth*1.25,Te=t.y+L+S.y*t.depth*1.25,we=.84+.16*Math.sin(u*1.35+t.phase),q=t.alpha*we;if(f.save(),f.translate(F,Te),t.kind==="petal"){const V=Math.sin(u*(t.layer==="near"?1.15:.78)+t.phase)*(t.layer==="near"?.42:.24),J=u*t.tumbleSpeed+t.tumblePhase,Ee=t.layer==="near"?.34+.66*Math.abs(Math.cos(J)):.68+.32*Math.abs(Math.cos(J)),Me=t.layer==="near"?.86+.14*Math.abs(Math.sin(J*.7)):1;f.rotate(t.rotation+V),f.scale(Me,Ee),f.globalAlpha=Math.min(1,q);const de=ve[`${t.palette}_${t.layer}`];if(de){const _=t.size/M*O;f.drawImage(de,-_/2,-_/2,_,_)}else{const[_,ye]=me[t.palette],Q=f.createLinearGradient(0,-t.size,0,t.size);Q.addColorStop(0,_),Q.addColorStop(1,ye),pe(f,t.size),f.fillStyle=Q,f.fill()}}else{const V=f.createRadialGradient(0,0,0,0,0,t.size*2.4);V.addColorStop(0,`rgba(255, 250, 253, ${q})`),V.addColorStop(.48,`rgba(255, 183, 213, ${q*.62})`),V.addColorStop(1,"rgba(255, 255, 255, 0)"),f.fillStyle=V,f.beginPath(),f.arc(0,0,t.size*2.4,0,Math.PI*2),f.fill()}f.restore()}}},ce=()=>{document.hidden?E!==0&&(window.cancelAnimationFrame(E),E=0):(k=performance.now(),$())};return document.addEventListener("visibilitychange",ce),$(),()=>{B=!0,E!==0&&(window.cancelAnimationFrame(E),E=0),document.removeEventListener("visibilitychange",ce),m&&(m.removeEventListener("webglcontextlost",ie),m.removeEventListener("webglcontextrestored",ne)),window.removeEventListener("resize",Z),window.removeEventListener("pointermove",re),window.removeEventListener("pointerleave",oe),r&&!C&&(r.gl.deleteTexture(r.texture),r.gl.deleteBuffer(r.positionBuffer),r.gl.deleteProgram(r.program),r.gl.deleteShader(r.vertexShader),r.gl.deleteShader(r.fragmentShader))}},[g,o,n,c,T,h,x,i]),T?null:z.jsxs(z.Fragment,{children:[g?z.jsx("canvas",{ref:l,className:`buyer-wallpaper-webgl ${W?"is-ready":""}`,"data-webgl-ready":W?"true":"false","aria-hidden":"true"}):null,o?null:z.jsx("canvas",{ref:b,className:"buyer-wallpaper-particles","aria-hidden":"true"})]})}export{Ae as BuyerAmbientFX};
