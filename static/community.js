const role = location.pathname.split("/").pop();
const roles = {resources:"Find food or shelter", volunteer:"Volunteer nearby", donate:"Donate supplies", rescue:"Request rescue assistance"};
const root = document.querySelector("#community");
function el(tag, text, parent=root) {
  const node=document.createElement(tag); node.textContent=text; parent.append(node); return node;
}
function link(label,url,parent) {
  const a=el("a",label,parent); a.href=url;return a;
}
function action(label, fn, parent=root) {
  const b=el("button",label,parent);b.type="button";b.className="save";b.onclick=fn;return b;
}
function maps(where,parent) {
  const q=encodeURIComponent(where);
  link("Google Maps","https://www.google.com/maps/search/?api=1&query="+q,parent);
  link("Apple Maps","https://maps.apple.com/?q="+q,parent);
}
async function api(data) {
  const r=await fetch("/community/api",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
  if(!r.ok) throw Error(await r.text());return r.json();
}
function position() {
  return new Promise((resolve,reject)=>navigator.geolocation.getCurrentPosition(p=>resolve([p.coords.latitude,p.coords.longitude]),()=>reject(Error("Location unavailable. Enable location access and retry.")),{timeout:12000}));
}
function miles(a,b) {
  const rad=Math.PI/180, h=Math.sin((b[0]-a[0])*rad/2)**2+Math.cos(a[0]*rad)*Math.cos(b[0]*rad)*Math.sin((b[1]-a[1])*rad/2)**2;
  return 7918*Math.asin(Math.min(1,Math.sqrt(h)));
}
if(root){
  if(!roles[role]){
    el("h1","How can we help?");
    for(const [id,title] of Object.entries(roles))link(title,"/community/"+id,root).className="role-card";
    link("Other · Resource management reports","/reports/stock",root).className="role-card";
  }else{
    link("← Choose another role","/",root);
    el("h1",roles[role]);
    const label=el("label","Search radius in miles ");
    const radius=el("input","",label);Object.assign(radius,{type:"number",min:5,max:100,value:25,required:true});
    const getRadius=()=>{if(!radius.reportValidity())throw Error("Choose 5 to 100 miles.");return Number(radius.value)};
    if(role!=="rescue"){
      const btn=action("Find nearby places",async()=>{
        btn.disabled=true;list.replaceChildren();
        try{
          const r=getRadius(), p=await position();
          info.textContent="Searching nearby…";
          const results=[];
          const bank=[30.05,-94.09], near=miles(p,bank);
          if(role!=="resources" && near<=r)results.push({name:"Southeast Texas Food Bank",where:"3845 S ML King Jr Parkway, Beaumont, TX",d:near,
            note:role==="volunteer"?"Food sorting and meal packing. Register for a shift before visiting.":"Food warehouse. Check the organizer’s food drive page for accepted items and dates.",
            url:role==="volunteer"?"https://setxfoodbank.org/get-involved/volunteer/":"https://setxfoodbank.org/share-your-christmas-food-drive-2/"});
          let failed=false;
          try{
            const query='[out:json][timeout:20];nwr(around:'+Math.ceil(r*1609.344)+','+p[0].toFixed(3)+','+p[1].toFixed(3)+')["social_facility"~"^(food_bank|soup_kitchen|shelter)$"];out center tags;';
            const resp=await fetch("https://overpass-api.de/api/interpreter?data="+encodeURIComponent(query),{signal:AbortSignal.timeout(25000)});
            if(!resp.ok)throw Error();
            const json=await resp.json();if(json.remark)failed=true;
            for(const obj of json.elements){
              const t=obj.tags,c=obj.center||obj, where=[c.lat,c.lon],d=miles(p,where);
              if(!t.name||d>r||!Number.isFinite(d)||results.some(x=>x.name===t.name&&Math.abs(x.d-d)<1))continue;
              results.push({name:t.name,d,where:where.join(","),note:t.social_facility.replaceAll("_"," ")+" · "+({volunteer:"Ask about volunteer openings.",donate:"Current needs unconfirmed. Contact before donating.",resources:"Confirm hours and eligibility before visiting."}[role]),organization:t["contact:website"]||t.website,url:"https://www.openstreetmap.org/"+obj.type+"/"+obj.id});
            }
          }catch{failed=true}
          info.textContent=results.length+" nearby places"+(failed?" · Live map directory unavailable":"")+" · Approximate straight-line distances";
          for(const x of results.sort((a,b)=>a.d-b.d)){
            const card=el("article","",list);el("h3",x.name+" · "+x.d.toFixed(1)+" mi",card);el("p",x.note,card);link("Source",x.url,card);if(/^https?:\/\//i.test(x.organization||""))link("Organization · needs and hours",x.organization,card);maps(x.where,card);
          }
        }catch(e){info.textContent=e.message}finally{btn.disabled=false}
      });
      const info=el("p","Search uses your approximate coordinates with OpenStreetMap’s Overpass service.");
      const list=el("div","");link("© OpenStreetMap contributors","https://www.openstreetmap.org/copyright",root);
    }
    if(role==="rescue"||role==="volunteer"){
      el("h2",role==="rescue"?"Share a request":"Receive nearby requests");
      if(role==="rescue")link("Immediate danger in the U.S.? Call 911","tel:911",root);
      el("p","Local demo. Only volunteers using this same server can receive requests. Keep this page open. Sharing expires after 30 minutes. Emergency services are not notified.");
      let contact;
      if(role==="volunteer"){const l=el("label","Optional contact to share when you respond ");contact=el("input","",l);contact.maxLength=150;}
      const msg=el("p",""), box=el("div","");let timer,key=sessionStorage.getItem("atlas-"+role);
      async function refresh(){
        try{
          const res=await api({op:"list",key}); box.replaceChildren();
          msg.textContent=role==="rescue"?"Request shared · "+res.matches.length+" volunteer responses":"Listening · "+res.matches.length+" nearby requests";
          for(const m of res.matches){
            const card=el("article","",box);
            if(role==="rescue")el("p","Volunteer responded · "+(m.contact||"No contact supplied"),card);
            else{el("p","Rescue assistance requested",card);maps(m.point.join(","),card);
              if(m.replied)el("p","Response sent",card);else action("Respond and share my optional contact",async()=>{try{await api({op:"reply",key,id:m.id});await refresh()}catch(e){msg.textContent=e.message}},card);}
          }
        }catch(e){msg.textContent=e.message;box.replaceChildren();if(e.message.startsWith("Session expired"))reset();}
      }
      function reset(){clearInterval(timer);key=null;sessionStorage.removeItem("atlas-"+role);start.disabled=false;stop.hidden=true;}
      function listen(){start.disabled=true;stop.hidden=false;refresh();timer=setInterval(refresh,10000);}
      const start=action(role==="rescue"?"Broadcast my location to nearby volunteers":"Enable nearby rescue requests",async()=>{
        start.disabled=true;
        try{const r=getRadius(),[lat,lon]=await position();({key}=await api({op:role,lat,lon,radius:r,contact:contact?.value||""}));sessionStorage.setItem("atlas-"+role,key);listen();}
        catch(e){msg.textContent=e.message;start.disabled=false}
      });
      const stop=action("Stop sharing",async()=>{try{await api({op:"stop",key});reset();box.replaceChildren();msg.textContent="Sharing stopped."}catch(e){msg.textContent=e.message}});
      stop.hidden=true;if(key)listen();
    }
  }
}
