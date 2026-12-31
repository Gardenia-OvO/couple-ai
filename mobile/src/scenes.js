// 所有插画共用图标里的两枚 i。这里只生成内置图形，不拼接账号资料或邀请文本。
const person = '<circle cx="182" cy="107" r="37"/><path d="M230 174C210 193 202 232 190 277C178 321 171 367 135 378C106 387 77 374 80 343C81 330 101 273 114 237C129 195 151 163 188 160C205 158 220 163 230 170Q233 172 230 174Z"/>';
const colors=["#ffc474","#fff2dd"];
const cap=`<g transform="rotate(-9 182 98)">
  <path fill="#073e40" d="M141 100Q142 61 177 59Q206 58 219 87Q238 88 246 100Q238 112 205 104L147 110Z"/>
  <path fill="#32bba2" d="M144 98Q146 60 178 62Q204 62 216 89Z"/>
  <path fill="#16887a" d="M146 97Q147 68 174 62Q160 77 164 95Z"/>
  <path d="M182 64Q196 70 198 91" fill="none" stroke="#97efd2" stroke-width="3.4"/>
  <ellipse cx="176" cy="61" rx="7" ry="4" fill="#ffda8b"/>
  <path fill="#065955" d="M144 96Q223 81 243 99Q234 106 205 101Q174 99 146 108Z"/>
  <path d="M145 96Q224 82 242 99" stroke="#acf1cf" stroke-width="4" stroke-linecap="round" fill="none"/>
  <path d="m179 69 2.6 6 6.5 2-6.5 2.5-2.6 7-2.4-7-6.3-2.5 6.3-2Z" fill="#fff2c6"/>
</g>`;
function blossom(x,y,k=1,petal="#ff8164",center="#ffe791"){
  return `<g transform="translate(${x} ${y}) scale(${k}) rotate(-13)">
    ${[0,72,144,216,288].map(a=>`<ellipse cy="-15" rx="10.4" ry="14.2" transform="rotate(${a})" fill="${petal}"/>`).join("")}
    <circle r="10" fill="${center}"/><circle r="3" cx="-2" cy="-2" fill="#fffbd9"/>
  </g>`;
}
const bloom=`<path d="M145 90Q127 89 117 73Q132 68 149 82M154 76Q149 58 164 48Q171 61 161 80Z" fill="#32a684"/>
  ${blossom(154,84,1.13,"#bd503c","#ffcb8b")}${blossom(155,82,1.02)}`;
function figure(who,x,y,r=13,dir=who===0?1:-1) {
  return `<g transform="translate(${x} ${y}) scale(${dir*r/37} ${r/37}) translate(-182 -107)" fill="${colors[who]}">${person}${who===0?cap:bloom}</g>`;
}
const lineArt=(d,c,w=2)=>`<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
const disc=(x,y,r,c)=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${c}"/>`;
const sparkles=(points,c="#ffe7ab")=>`<g fill="${c}">${points.map(([x,y,r=1])=>`<path transform="translate(${x} ${y}) scale(${r})" d="M0-7Q.9-1 5.6 0Q1 .7 0 7Q-.6 1-5.6 0Q-.7-.8 0-7Z"/>`).join("")}</g>`;
function sky(a,b){
  return `<defs><linearGradient id="is-sky" x1=".2" y1="0" x2=".35" y2="1"><stop stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><path d="M0 0H200V200H0Z" fill="url(#is-sky)"/>`;
}
function heart(x,y,r=1,color="#ff8963"){
  return `<path fill="${color}" transform="translate(${x} ${y}) scale(${r})" d="M0 8C-6 3-11 0-9-5Q-6-11 0-5Q6-11 9-5C11 0 6 4 0 8Z"/>`;
}
// 等待时，未确认的一侧留空，时钟落在原来的位置。
function clockAt(x,y,r=1){
  return `<g data-clock="waiting" transform="translate(${x} ${y}) scale(${r})">
    <circle r="21" fill="#064547" opacity=".28" cy="2"/>
    <circle r="20" stroke="#fff3c9" stroke-width="1.6" stroke-dasharray="2 4.3" fill="none" stroke-linecap="round"/>
    <circle r="16" fill="#ffca77"/><circle r="13.4" fill="#fff5d9"/>
    ${lineArt("M0-8V0l6 4","#075753",2.7)}
    ${disc(0,0,2,"#ed8451")}
    <g fill="#fff4cf"><circle cy="28" cx="-7" r="1.9"/><circle cy="28" r="2.1"/><circle cy="28" cx="7" r="1.9"/></g>
  </g>`;
}
// pose 为 -1 时两人同框，0 为左侧角色在等，1 为右侧角色在等。
function cast(pose,man,woman,mx,my,fx,fy,scale=1){
  return (pose===1?clockAt(mx,my,scale):man)+(pose===0?clockAt(fx,fy,scale):woman);
}

function dining(pose){return `<svg viewBox="25 0 183 183" class="scene" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
  <defs>
    <linearGradient id="is-beam" x1=".5" x2=".5" y1="0" y2="1"><stop stop-color="#ffe6a0" stop-opacity=".34"/><stop offset="1" stop-color="#ffdc7d" stop-opacity=".01"/></linearGradient>
    <linearGradient id="is-window" x2="0" y2="1"><stop stop-color="#0e625d"/><stop offset="1" stop-color="#147a6a"/></linearGradient>
    <pattern id="is-gingham" width="22" height="22" patternUnits="userSpaceOnUse" patternTransform="rotate(-5)"><path fill="#f47947" opacity=".31" d="M0 0h11v22H0Z"/><path fill="#f47947" opacity=".32" d="M0 0h22v11H0Z"/></pattern>
    <path id="is-star" d="M0-7Q.8-.8 5.4 0 .8.6 0 7-.6 1-5.4 0-.6-.7 0-7Z"/>
  </defs>
  <path d="M44 154V82a75 75 0 0 1 150 0v72Z" fill="url(#is-window)"/>
  <path d="M44 77Q57-19 154 15M45 82h145m-31-60v98M81 19v102" stroke="#68ad8c" stroke-opacity=".26" fill="none" stroke-width="1.4"/>
  <path d="M56 118 99 37h36l65 91Z" fill="url(#is-beam)"/>
  <path d="M116 -105V23" stroke="#ffc474" stroke-width="1.5"/>
  <circle cx="116" cy="23" r="5.2" fill="#de9147"/><ellipse cx="116" cy="38" rx="7.5" ry="6.8" fill="#ffefba"/>
  <path d="M92 38q6-16 24-16t24 16Z" fill="#ffb756"/><path d="M98 35q5-10 16-11" fill="none" stroke="#ffe0a1" stroke-width="2" stroke-linecap="round"/>
  <rect x="90" y="36.5" width="52" height="3.5" rx="1.75" fill="#ffcf78"/>
  <g fill="#ffe1a2"><use href="#is-star" transform="translate(56 39) scale(.84)"/><use href="#is-star" transform="translate(188 39) scale(.82)"/><use href="#is-star" transform="translate(146 57) scale(.58)"/><use href="#is-star" transform="translate(34 84)"/><use href="#is-star" transform="translate(76 15) scale(.45)"/>
  <circle cx="41" cy="62" r="1.6"/><circle cx="31" cy="26" r="1.5"/><circle cx="155" cy="17" r="1.4"/><circle cx="91" cy="64" r="1.3"/><circle cx="176" cy="56" r="1.2"/><circle cx="25" cy="98" r="1.3"/></g>
  <path fill="#003a38" d="M0 183q20-23 45-33l110-13 50 3v43Z"/>
  <path fill="none" stroke="#389681" stroke-width="6.5" stroke-linecap="round" d="M46 173 29 115q-4-16 12-15l15 2m132 72 14-58q3-13-11-12h-12"/>
  ${cast(pose,figure(0,69,81,12.4)+lineArt("M62 111q0 17 27 7",colors[0],9),
    figure(1,164,81,12.4)+lineArt("M171 111q-6 16-26 7",colors[1],9),69,78,164,78,.91)}
  <path fill="#ffe0aa" d="M60 133Q115 118 170 133l12 54H44Z"/>
  <path fill="url(#is-gingham)" d="M60 133Q115 118 170 133l12 54H44Z"/>
  <ellipse cx="115" cy="132" rx="57" ry="12.8" fill="#ffedcd"/>
  <path fill="#ffc579" d="M78 134q5-7 13-5 8 1 9 5-12 5-22 0Zm50-1q9-9 20 0-9 5-20 0Z"/>
  <g fill="#ed7953"><circle cx="90" cy="131" r="3"/><circle cx="135" cy="132" r="2.6"/><circle cx="97" cy="133" r="1.45"/></g>
  <path d="M89 132q-6-1-6-5 6 0 6 5m0 0q-1-5 4-7 1 6-4 7m50 1q0-6 4-6 1 4-4 6" fill="#55976d"/>
  <path d="M72 135q13 9 32 0m20-1q14 8 29-1" fill="none" stroke="#547e69" stroke-width="1.6" stroke-linecap="round"/>
  <g stroke="#fff1d6" stroke-width="1.5" fill="none" stroke-linecap="round"><path d="M77 128v-9m-3 9h6m-8-18h10q.6 10-5 10t-5-10Zm80 18v-9m-3 9h6m-8-18h10q.6 10-5 10t-5-10Z"/></g>
  <path d="M72 114h10q-1 6-5 5t-5-5m75 0h10q-1 6-5 5t-5-5" fill="#ff945f"/>
  <path d="M114 122q4-13-2-23m3 15q5-10 10-13" stroke="#254b39" stroke-width="1.45" fill="none"/>
  <path d="M115 114q-10 0-12-10 7 0 12 10m1-2q7-9 15-5-5 6-15 5" fill="#8ab67c"/>
  <path d="M104 90q5-1 7 4 0-6 4-7 3 3 1 7 4-4 6-1-1 9-9 9-8 0-9-12Z" fill="#ff8662"/>
  <circle cx="125" cy="99" r="4.4" fill="#ffbd69"/>
  <path d="M109 117h12q-3 4 0 8 5 11-6 11t-6-11q3-4 0-8Z" fill="#498c7c"/>
  <g fill="#338b72"><path d="M204 184q-29-11-32-31 19 2 32 31M198 170q-19-19-11-37 14 8 11 37"/><path d="M188 184q3-34 25-46v45ZM0 185q23-24 39-21-3 15-39 21m30-2q-9-28-23-32 0 17 23 32m7-6q-4-23 17-37-2 25-17 37"/></g>
  <path d="M6 184q31-12 48-9-5 8-6 9m116 0q12-10 35-4l-1 4Z" fill="#175f53"/>
</svg>`;
}


// 星空电影院
function cinema(pose){
  const seats=[0,1].map(i=>`<g transform="translate(${i?118:9} 109)">
    <rect width="73" height="72" rx="20" fill="#722e44"/>
    <rect x="3" y="1" width="67" height="62" rx="17" fill="#bd4c49"/>
    <path d="M8 28Q3 4 24 4h28q11 2 14 15-7-8-16-7H24Q14 12 8 28" fill="#e87358"/>
    <path d="M-8 61Q20 46 74 55L75 95H-8Z" fill="#67243a"/>
  </g>`).join("");
  let kernels="";
  for(const [x,y] of [[79,137],[88,130],[94,138],[102,127],[112,132],[122,139],[108,140],[87,140],[99,139],[118,143]]){
    kernels+=`<g transform="translate(${x} ${y}) rotate(${x*6})"><path d="M-6-1a5 5 0 1 1 9-4Q11-2 6 3Q7 10-1 6C-8 9-11 1-6-1Z" fill="#ffdb8b" stroke="#efad57" stroke-width="1"/><path d="M-6 0Q-7-6-3-6T2-3Q0-5-1-1Z" fill="#fff7d6"/></g>`;
  }
  return sky("#282244","#101b2c")+`
    <rect x="19" y="16" width="162" height="95" rx="8" fill="#ffc88a"/>
    <rect x="22" y="19" width="156" height="89" rx="6" fill="#314874"/>
    <path d="M22 98Q91 117 168 20h10v88H22Z" fill="#476d92"/>
    <path d="M15 93Q116 87 184 47v56H15Z" fill="#8496b0"/>
    <path fill="#ffdf92" d="M109 27a24 24 0 1 0 13 36c-23 5-32-22-13-36Z"/>
    <path fill="#223452" d="m20 90 35-23 15 7 16-6 39 20 44-38 14 6v54H20Z"/>
    <path fill="#1a273b" d="M22 83q26-16 67 6t88-13v35H22Z"/>
    <path d="m49 54 28-14-23 15m64-5 35-17-31 18" fill="#c9eff9"/>
    ${sparkles([[51,54,.66],[66,29,.54],[78,63,.38],[120,49,.92],[133,32,.48],[141,64,.54],[93,78,.46],[105,85,.32]],"#fffad0")}
    <path fill="#812f43" d="M0 0H56Q50 58 27 77Q39 86 36 139H0ZM200 0h-56q5 51 29 77-14 24-11 62h38Z"/>
    <path fill="#ba4d52" d="M15 0h34Q46 49 22 77L0 83Zm185 0h-46q7 39 25 77l24 8Z"/>
    <path fill="#74223c" d="m26 6 13 5q-5 37-20 58zm151 0-13 5q4 30 17 53Z"/>
    ${lineArt("M6 82l22-5m145-1 25 6","#ffbd70",5)}
    ${seats}
    ${cast(pose,figure(0,56,99,14)+lineArt("M51 137Q61 148 82 135",colors[0],10),
      figure(1,144,99,14)+lineArt("M150 136Q137 145 116 135",colors[1],10),55,98,145,98)}
    <path fill="#40233b" d="M0 186Q14 143 80 166L113 167Q158 146 200 188v12H0Z"/>
    <path fill="#aa3c48" d="M19 161q0-25 15-20t10 27Zm162 0q0-25-15-20t-10 27Z"/>
    <path fill="#eee9cb" d="M74 142h52l-8 44H82Z"/>
    ${kernels}
    <path fill="#ec624c" d="M74 142h8l7 44h-7Zm15 0h8l1 44h-7Zm15 0h8l-3 44h-7Zm15 0h7l-8 44h-7Z"/>
    <rect x="71" y="140" width="58" height="6" rx="3" fill="#ffefd1"/>
    <ellipse cx="100" cy="162" rx="14" ry="10" fill="#ffc05d" stroke="#ffefd3" stroke-width="2"/>
    ${sparkles([[100,162,.99],[40,54,.45],[71,120,.68],[123,119,.45]],"#fff6d6")}
    ${lineArt("M132 163l9-15 9-5","#aad8ba",3)}
    <path d="M125 159h25l-4 25h-17Z" fill="#29978b"/><rect x="123" y="157" width="29" height="5" rx="2.5" fill="#d7edce"/>
  `;
}
function pine(x,y,k,c){
  return `<g fill="${c}" transform="translate(${x} ${y}) scale(${k})"><path d="M0-43-10-23h4L-16-8h6L-21 7H21L10-8h6L6-23h4Z"/><rect x="-2" y="4" width="4" height="14"/></g>`;
}
function cloud(x,y,k,c="#fff3cd"){
  return `<path transform="translate(${x} ${y}) scale(${k})" d="M0 0q1-9 10-7Q16-24 29-11q12-1 13 6 8-2 9 5Z" fill="${c}"/>`;
}
// 周末远足
function mountain(pose){
  function hiker(i,x,y){
    const jacket=i?"#ee7751":"#e57847";
    return `<g transform="translate(${x} ${y}) scale(${i?-1:1} 1)">
      <g transform="rotate(18 -18 45)">
        <rect x="-37" y="18" width="28" height="41" rx="10" fill="${jacket}"/>
        <rect x="-39" y="16" width="31" height="13" rx="5" fill="${i?"#ffb066":"#f19c4f"}"/>
        <path d="M-31 36h14v13h-14Z" fill="#ffc477"/>
        ${lineArt("M-30 20v8m15-8v8","#763f32",2)}
      </g>
      ${lineArt("M-20 68l-12 24m19-24 13 20",colors[i],8)}
      ${lineArt("M-33 91h9m22-3H6","#173f3c",7)}
      ${figure(i,0,0,12,1)}
      ${lineArt("M-13 20Q9 24 0 43","#dd7851",4)}
      ${lineArt("M29 31l-9 59","#80432e",3)}
      ${lineArt("M29 30l-1 9","#174c41",5)}
      ${lineArt("M3 34q9 12 24 4",colors[i],8)}
    </g>`;
  }
  return sky("#51afb3","#ffe9aa")+`
    ${disc(128,43,28,"#fff3b145")}${disc(128,43,19,"#ffdf82")}
    ${cloud(23,41,.86)}${cloud(103,51,.62)}${cloud(149,65,1.2)}
    <path fill="#548887" d="M0 84 42 52 104 85 144 59 200 90V157H0Z"/>
    <path fill="#346c70" d="M0 124 84 33 113 65 125 55 197 117Z"/>
    <path fill="#255761" d="m85 33 3 29-9 8 16 28-1 19 42-20 18 7-28-49-12 10Z"/>
    <path fill="#fff2cd" d="m56 63 28-30 30 32-15-4-5 5-13-13-7 8-3-5Zm58 4 11-12 14 15-13-5-4 4-4-4Z"/>
    <path fill="#458779" d="M0 57 75 92 117 102 200 67v65H0Z"/>
    <path fill="#93d0b7" d="M22 101Q112 98 184 102l-25 42H45Z"/>
    <path fill="#317766" d="M0 84l95 22-42 4-12 21L0 141Zm200-8-89 34 55-3-18 26 52-4Z"/>
    ${lineArt("M91 111h18m-26 5h19m6 5h13","#e8ebbf",1.5)}
    ${pine(12,114,1.38,"#10564e")}${pine(29,118,.91,"#1b6754")}${pine(182,116,1.27,"#1d6459")}${pine(198,115,1.78,"#104e47")}
    <path d="M0 120Q53 142 98 125T200 99V200H0Z" fill="#81ab63"/>
    <path d="M93 125Q159 121 156 144T52 200h85q89-67 13-75-27-3-57 0" fill="#eec383"/>
    <path d="M0 141Q61 129 140 160L90 196H0Z" fill="#407e57"/>
    ${lineArt("M31 58v75","#604b3c",2.2)}
    <path d="M32 58q8-4 21 0l-21 12Z" fill="#fc7449"/>
    ${cast(pose,hiker(0,62,86),hiker(1,139,87),56,86,145,86,1.05)}
    <path d="M0 165q12 10 24 3t32 3l38 29H0Zm200-21-28 9q-1 21-18 17-9 20-47 30h93Z" fill="#105348"/>
    ${blossom(44,165,.22,"#fff4d1","#f79c55")}${blossom(69,181,.17)}${blossom(33,154,.14)}${blossom(158,169,.2,"#ffca68")}${blossom(169,157,.13,"#fff2cc")}
    ${sparkles([[108,30,.63],[162,68,.5],[70,47,.48]],"#fff9da")}
  `;
}


function coffee(pose){
  function cup(x,y,k,c){
    return `<g transform="translate(${x} ${y}) scale(${k} 1)">
      <ellipse cx="0" cy="12" rx="23" ry="4.6" fill="#b76041"/>
      <ellipse cx="0" cy="10" rx="21" ry="4" fill="#fff2d9"/>
      ${lineArt("M-12-5q-13-5-9 5 1 4 9 4",c,3.5)}
      <path d="M-15-8h30q0 20-15 20T-15-8Z" fill="${c}"/>
      <ellipse cy="-8" rx="15.2" ry="5" fill="#ffedc9"/>
      <ellipse cy="-7.5" rx="12.5" ry="3.7" fill="#98512b"/>
      ${heart(0,-7,.39,"#ffdeb2")}
      ${lineArt("M-4-18c-7-9 7-10 1-21m8 21q-3-5 3-11","#fff9e6",2.2)}
    </g>`;
  }
  return sky("#387771","#174942")+`
    <rect x="18" y="27" width="164" height="108" rx="4" fill="#164b47" stroke="#e6b26c" stroke-width="6"/>
    <path d="M23 35h154v81H23Z" fill="#618f88"/>
    <path d="M23 77q15-33 36-11 23-27 36 2 21-20 35 8 22-43 47-18v67H23Z" fill="#326e60"/>
    <path d="M23 104q19-26 46-11 13-14 23-6 10-10 18 0c16-15 32 3 41 1 11-7 15-15 26-9v47H23Z" fill="#205548"/>
    <path d="M26 35 0 98v22h14l42-85ZM74 35l-37 80h5l37-80Zm66 0-38 80h9l38-80Z" fill="#c8e5c7" opacity=".21"/>
    ${lineArt("M33 50l-4 7m46-12-6 9m15 26-5 7m52-39-5 8m33-5-4 7m-53 10-2 4m61 20-6 10","#a0cfc2",1.8)}
    ${lineArt("M17 113h165M100 34v78","#dd9b64",5)}
    <path d="M0 42h200v7H0Z" fill="#182f32" opacity=".32"/>
    ${Array.from({length:9},(_,i)=>`<path transform="translate(${i*24-8} 0)" d="M${(4-i)*3} 0h21L24 39a12 11 0 0 1-24 0Z" fill="${i%2?"#fff0ca":"#ea8050"}"/>`).join("")}
    ${lineArt("M0 32h200","#9f502c",2)}
    <path d="M0 121h200v79H0Z" fill="#2e5551"/>
    ${lineArt("M5 199l4-80q3-8 17-6l21 2m148 84-4-80q-3-8-17-6l-21 2","#d68b50",7)}
    ${cast(pose,figure(0,51,81,13.5)+lineArt("M44 115Q37 130 63 135",colors[0],10),
      figure(1,149,81,13.5)+lineArt("M156 115Q163 130 137 135",colors[1],10),51,80,149,80,.98)}
    <path d="M23 157q78-34 154 0l7 43H16Z" fill="#935335"/>
    <ellipse cx="100" cy="153" rx="84" ry="22" fill="#fab568"/>
    <ellipse cx="100" cy="151" rx="84" ry="20" fill="#f6ce91"/>
    ${cup(69,138,1,"#e37551")}${cup(131,138,-1,"#259787")}
    <ellipse cx="100" cy="157" rx="23" ry="6" fill="#fff4ca"/>
    <g fill="#dd8339" stroke="#ffe3a2" stroke-width="1.5">
     <path d="M81 156q2-11 14-12l7 7-13 3-3 5Zm38 0q-2-11-14-12l-7 7 13 3 3 5Z"/>
     <path d="M89 148q10-9 22 0l-4 9H93Z"/><path d="M94 145q5-5 12 0l-2 11h-8Z"/>
    </g>
    <path fill="#3f8e6c" d="M10 173q-9-23 5-40 17 18 11 38-4-25 17-34-1 24-17 37m144-2q-18-11-12-31 14 8 14 27-3-31 21-39-1 18-21 45Z"/>
    ${sparkles([[77,65,.62],[121,84,.75],[32,88,.53],[169,66,.8]])}
  `;
}
function gift(x,y,k,c,tie){
  return `<g transform="translate(${x} ${y}) scale(${k})">
    ${lineArt("M0 0C-22-4-7-22 0 0 10-21 19-3 0 0",tie,3)}
    <rect x="-19" y="3" width="38" height="31" rx="3" fill="${c}"/>
    <rect x="-21" y="-1" width="42" height="10" rx="3" fill="${c}"/>
    <path d="M-19 9h38v3h-38Z" fill="#553738" opacity=".25"/>
    <path d="M-4-1h8v35h-8Z" fill="${tie}"/>
  </g>`;
}
function anniversary(pose){
  const berries=[-28,-14,0,14,28].map(x=>`<g transform="translate(${100+x} ${140-4*Math.cos(x*.11)})">
    <path d="M-5 1Q-5-6 0-7T5 1Q-1 6-5 1" fill="#d84947"/><path fill="#77ac78" d="M0-6q-4-6-6-2l6 2q3-6 6-4Q5-6 0-6"/>
  </g>`).join("");
  return sky("#412e58","#be6258")+`
    <circle cx="100" cy="103" r="77" fill="#672748" opacity=".38"/><circle cx="100" cy="103" r="67" fill="#f2956e" opacity=".13"/>
    ${lineArt("M-5 17Q100 76 206 15","#f1bb7d",1.5)}
    ${Array.from({length:9},(_,i)=>{const x=20+i*20,y=46-.0027*(x-100)**2;return disc(x,y+4,7,"#ffd36b3d")+disc(x,y+4,3.2,"#ffea94")}).join("")}
    ${sparkles([[82,18,.7],[28,61,.85],[103,27,1.2],[126,21,.55],[152,58,.82],[176,80,.7],[25,120,.7],[185,123,1],[123,91,.68],[73,98,.55]])}
    ${heart(99,75,1.88,"#ff826e")}${heart(78,66,.57,"#ffcd88")}${heart(122,58,.54,"#ffc08b")}
    ${lineArt("M87 71q0-6 6-5","#ffcab0",3)}
    ${cast(pose,figure(0,51,88,13.5)+lineArt("M47 121Q58 133 73 115",colors[0],10),
      figure(1,149,88,13.5)+lineArt("M153 121Q142 133 127 115",colors[1],10),51,88,149,88)}
    <path d="M0 163q100-30 200 0v37H0Z" fill="#1f5756"/>
    <ellipse cx="100" cy="163" rx="88" ry="14" fill="#2e8075"/>
    <ellipse cx="100" cy="164" rx="48" ry="9" fill="#ffdc9e"/>
    ${[92,108].map(x=>`<g transform="translate(${x} 116)">
      ${disc(0,-13,12,"#ffdb7a2c")}<rect x="-2.5" y="-9" width="5" height="16" rx="1" fill="#ffc66a"/>
      ${lineArt("M-2-8l4 3m-4 2 4 3","#fff3d0",1.5)}
      <path d="M0-10q-7-1 1-13-1 6 2 8 2 6-3 5Z" fill="#ffce62"/>${disc(0,-13,1.9,"#fffae4")}
    </g>`).join("")}
    <rect x="78" y="119" width="44" height="22" rx="5" fill="#ffa88d"/>
    <ellipse cx="100" cy="119" rx="22" ry="4" fill="#fff4d9"/>
    <path d="M78 119v6q6 4 11 0 4-2 6 3t10 0q2-5 6-3 5 4 11 0v-6Z" fill="#fff4d9"/>
    <rect x="65" y="139" width="70" height="24" rx="5" fill="#f18a6c"/>
    <path d="M65 156q32 9 70 0v6q-35 10-70 0Z" fill="#ffdeb7"/>
    <ellipse cx="100" cy="140" rx="35" ry="6.5" fill="#fff1cc"/>
    <path d="M65 140v6q4 6 10 2t9 2q6 6 11 0 5-4 10 1 6 6 12-2 3-4 8 0 5 3 10-1v-8Z" fill="#fff1cc"/>
    ${berries}
    ${gift(50,148,.87,"#f56553","#ffcf76")}${gift(151,142,.83,"#ffcf75","#ee7550")}
    ${sparkles([[78,168,.6],[136,179,.83],[78,83,.49],[42,120,.45]],"#fff4e1")}
  `;
}


function dusk(){
  return sky("#ed875d","#ffdc8c")+`
    ${disc(106,71,48,"#ffdf8f65")}${disc(106,71,34,"#fff0b1")}
    ${cloud(19,56,.92)}${cloud(128,47,.78)}
    <path d="M0 64Q48 49 94 91L0 112ZM94 91Q146 81 169 62T200 54v50Z" fill="#c88552"/>
    <path d="M0 76Q63 70 87 96L0 113Zm124 20q33-33 76-23v34Z" fill="#806750"/>
    <path fill="#e6a765" d="M0 90H200V200H0Z"/>
    ${lineArt("M0 90h200m-119 4h49m-39 5h20m-33 7h45m-27 8h38m-49 6h34m-42 7h20","#ffe5a1",2.7)}
    ${lineArt("M52 38q7-2 11 5 1-7 9-8m3-10q5 0 8 5 2-6 7-7m33 37q5-2 7 3 1-5 6-6","#674942",1.9)}
    <path d="M0 116Q63 139 200 109V200H0Z" fill="#20584a"/>
    <path d="M0 151Q72 118 157 133L200 170V200H0Z" fill="#477257"/>
    <path d="M35 164q39-25 120-13l31 49H41Z" fill="#d29250"/>
    <path d="M24 149Q47 87 22 26L0 37v8q25 31 9 103Z" fill="#205349"/>
    ${lineArt("M15 104Q42 64 54 59M29 82 13 38M167 139Q146 89 194 33M170 100q14-32 28-36","#225347",7)}
    ${[[1,62,42],[13,35,35],[36,53,19],[179,29,41],[169,58,20],[193,72,24],[163,32,19],[202,107,21],[3,120,22]].map(([x,y,r],i)=>disc(x,y,r,i%3?"#196755":"#124c46")).join("")}
    <path d="M11 79Q36 87 47 73 26 69 11 79M137 14q-18 4-16 20 17-9 16-20m14 41q-26-21-34-5 17 1 34 5M48 53q16-1 18 8-14 3-18-8" fill="#68a16b"/>
    ${sparkles([[61,58,.54],[173,78,.6],[42,90,.62],[146,78,.43],[134,35,.69]])}
  `;
}
const hedges=`<path fill="#154e44" d="M0 200V134q22-9 41 37 33-13 51 29Zm200 0v-65q-42-6-58 38-25-4-39 27Z"/>
  <path d="M18 145q25 1 31 26-24-4-31-26M53 181q-6-20 17-23 0 17-17 23m-42-20q14-9 29 8-18 2-29-8M132 183q-14-25-21-14 5 13 21 14m5-7q16-26 32-19-5 12-32 19m22-22q0-20 26-27-2 17-26 27" fill="#4c926b"/>
  ${blossom(43,162,.24)}${blossom(60,172,.17,"#ffd078")}${blossom(157,164,.24,"#ffca6b")}${blossom(136,177,.17)}
  ${sparkles([[28,118,.54],[124,141,.4],[156,127,.6],[74,155,.6]])}`;
// 空闲时散步，发出邀请后在长椅边等。钟与人物整体换位，钟面不翻转。
function stroll(pose){
  if(pose>=0)return bench(pose);
  function walker(i){
    return `<g transform="translate(${i?125:75} ${i?81:76}) scale(${i?-1:1} 1)">
      ${lineArt("M-18 66l-5 19m10-22 13 18",colors[i],7)}
      ${lineArt("M-25 85h8m14-4h8","#613a29",7)}
      <path d="M-5 22Q-21 35-40 21l-4 11 4-1 1 5q20 10 37-8Z" fill="${i?"#f78965":"#179d8a"}"/>
      ${figure(i,0,0,i?11.2:12,1)}
      ${lineArt("M-11 22 6 26",i?"#fd9d76":"#209b87",6)}
      ${lineArt(i?"M-2 34Q7 49 25 43":"M-2 35Q13 52 25 48",colors[i],7)}
    </g>`;
  }
  return dusk()+walker(0)+walker(1)+heart(104,62,.73)+hedges;
}
function bench(pose){
  return dusk()+`
    <path d="M39 113h122v21H39Z" fill="#1b4743"/>
    ${lineArt("M47 100v63m106-63v63","#0a3e3d",7)}
    <rect x="31" y="101" width="138" height="14" rx="3" fill="#975639"/>
    <rect x="31" y="116" width="138" height="13" rx="3" fill="#975639"/>
    <rect x="26" y="138" width="148" height="9" rx="4" fill="#7e4631"/>
    <path d="M33 131h134l8 9H25Z" fill="#d38142"/>
    ${lineArt("M33 103h134m-134 15h134M28 139h144","#f5ae67",2)}
    ${clockAt(pose?61:139,79,1.13)}
    <g transform="translate(${pose?133:67} 67) scale(${pose?-1:1} 1)">
      ${figure(pose,0,0,14,1)}
      ${lineArt("M-16 67L8 69 14 93M-10 69l8 5-4 20",colors[pose],9)}
      ${lineArt("M12 93h7m-26 1h7","#153f38",7)}
      <g transform="translate(21 41) rotate(17)">
       <rect x="-5" y="-11" width="13" height="21" rx="3" fill="#093a3a"/>
       <rect x="-3" y="-9" width="9" height="16" rx="1.5" fill="#9cdebf"/>
       ${lineArt(pose===1?"M5-2l-2 3-4-5":"M-1-2l2 3 4-5","#155042",1.5)}
      </g>
      ${lineArt("M-4 37Q-2 58 19 46",colors[pose],9)}
    </g>
    ${hedges}
  `;
}

export const scenes = {
  dining: { label: "约饭", title: "一起去吃饭", draw: dining },
  cinema: { label: "电影", title: "一起看电影", draw: cinema },
  hike: { label: "出游", title: "一起去看山", draw: mountain },
  cafe: { label: "咖啡", title: "一起喝咖啡", draw: coffee },
  anniversary: { label: "纪念日", title: "庆祝纪念日", draw: anniversary },
  walk: { label: "散步", title: "一起去散步", draw: stroll },
};

const cache = new Map();
export function illustration(key, actor = -1) {
  const id = key + actor;
  if (!cache.has(id)) {
    const body = scenes[key].draw(actor);
    const svg = key === "dining" ? body : '<svg viewBox="0 0 200 200">' + body + '</svg>';
    cache.set(id, "data:image/svg+xml;charset=UTF-8," +
      encodeURIComponent(svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ')));
  }
  return cache.get(id);
}
