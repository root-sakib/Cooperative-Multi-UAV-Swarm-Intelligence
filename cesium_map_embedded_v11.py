import argparse
import ctypes
import ctypes.wintypes
import http.server
import json
import os
import socketserver
import threading
import time
import urllib.request
import urllib.error
import urllib.parse

import webview

from pathlib import Path

TOKEN_FILE = Path(__file__).resolve().parent / "cesium_token.txt"

CESIUM_TOKEN = ""

if TOKEN_FILE.exists():
    CESIUM_TOKEN = TOKEN_FILE.read_text(encoding="utf-8").strip()

    if CESIUM_TOKEN.startswith("CESIUM_ION_TOKEN="):
        CESIUM_TOKEN = CESIUM_TOKEN.split("=", 1)[1].strip()

    CESIUM_TOKEN = CESIUM_TOKEN.strip('"').strip("'")

if not CESIUM_TOKEN:
    print("WARNING: Cesium token was not loaded.")
else:
    print("Cesium token loaded successfully.")
HOST = "127.0.0.1"
START_PORT = 8765
COMMAND_FILE = None

WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
WS_BORDER = 0x00800000
WS_DLGFRAME = 0x00400000
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080

user32 = ctypes.windll.user32
PTR = ctypes.c_longlong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long

GetWindowLong = user32.GetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user32.GetWindowLongW
SetWindowLong = user32.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user32.SetWindowLongW
SetParent = user32.SetParent
MoveWindow = user32.MoveWindow
ShowWindow = user32.ShowWindow
IsWindow = user32.IsWindow
GetClientRect = user32.GetClientRect

HTML = r"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>AI Drone 3D Map</title>
<script>
window.CESIUM_BASE_URL = "https://unpkg.com/cesium@1.124.0/Build/Cesium/";
</script>
<script src="https://unpkg.com/cesium@1.124.0/Build/Cesium/Cesium.js"></script>
<link href="https://unpkg.com/cesium@1.124.0/Build/Cesium/Widgets/widgets.css" rel="stylesheet">
<style>
html,body,#cesiumContainer{width:100%;height:100%;margin:0;padding:0;overflow:hidden}
#status{position:absolute;left:12px;top:12px;z-index:9999;padding:9px 12px;border-radius:6px;background:rgba(5,17,27,.88);color:#fff;font:13px Arial;border:1px solid rgba(117,231,255,.45)}
#status b{color:#75e7ff}
</style>
</head>
<body>
<div id="cesiumContainer"></div>
<div id="status"><b>AI DRONE 3D MAP</b><br>Starting...</div>
<script>
Cesium.Ion.defaultAccessToken = __CESIUM_ION_TOKEN__;
let viewer=null, targetEntity=null;
const droneEntities=new Map();
const droneColors=["#60d6ff","#ffcc66","#ad7aff","#57e69a","#ff7b87","#58a7ff","#f68cff","#ff9e5e","#78e5c2","#b7d2ff","#8cffd1","#ffd47e"];
function droneSvg(color){
  return "data:image/svg+xml;charset=utf-8,"+encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">`+
    `<g fill="none" stroke="${color}" stroke-width="4" stroke-linecap="round">`+
    `<path d="M16 20L48 44M48 20L16 44"/><circle cx="16" cy="20" r="7" fill="#07131e"/><circle cx="48" cy="20" r="7" fill="#07131e"/><circle cx="16" cy="44" r="7" fill="#07131e"/><circle cx="48" cy="44" r="7" fill="#07131e"/>`+
    `<rect x="25" y="24" width="14" height="16" rx="4" fill="${color}" stroke="#ffffff"/>`+
    `<path d="M32 17V8" stroke="#75e7ff"/><circle cx="32" cy="7" r="3" fill="#75e7ff" stroke="#ffffff"/>`+
    `</g></svg>`);
}

function status(x){
  document.getElementById("status").innerHTML="<b>AI DRONE 3D MAP</b><br>"+x;
}
function markTarget(position,text){
  if(targetEntity) viewer.entities.remove(targetEntity);
  targetEntity=viewer.entities.add({
    name:"MISSION TARGET",
    position:position,
    point:{pixelSize:15,color:Cesium.Color.CYAN,outlineColor:Cesium.Color.WHITE,outlineWidth:2,
           heightReference:Cesium.HeightReference.CLAMP_TO_GROUND},
    label:{text:"MISSION TARGET\n"+text,font:"bold 14px sans-serif",
           fillColor:Cesium.Color.WHITE,outlineColor:Cesium.Color.BLACK,outlineWidth:3,
           style:Cesium.LabelStyle.FILL_AND_OUTLINE,
           verticalOrigin:Cesium.VerticalOrigin.BOTTOM,
           pixelOffset:new Cesium.Cartesian2(0,-18)}
  });
}
async function sendSelection(kind,cartographic,name){
  const lat=Cesium.Math.toDegrees(cartographic.latitude);
  const lon=Cesium.Math.toDegrees(cartographic.longitude);
  const h=Number(cartographic.height||0);
  markTarget(Cesium.Cartesian3.fromRadians(cartographic.longitude,cartographic.latitude,cartographic.height),name);
  status("Selected <b>"+name+"</b><br>"+lat.toFixed(6)+", "+lon.toFixed(6));
  if(window.pywebview&&window.pywebview.api){
    await window.pywebview.api.save_selection({kind:kind,name:name,latitude:lat,longitude:lon,height:h});
  }
}

function updateDrones(drones){
  if(!viewer) return;
  const seen=new Set();
  (drones||[]).forEach((d,i)=>{
    const id=String(d.id); seen.add(id);
    const lat=Number(d.latitude), lon=Number(d.longitude), alt=Math.max(8,Number(d.altitude));
    const pos=Cesium.Cartesian3.fromDegrees(lon,lat,alt);
    const heading=Number.isFinite(Number(d.heading))?Number(d.heading):0;
    const color=droneColors[i%droneColors.length];
    let e=droneEntities.get(id);
    if(!e){
      e=viewer.entities.add({
        name:d.name||("UAV-"+id),
        position:pos,
        billboard:{image:droneSvg(color),width:d.leader?34:28,height:d.leader?34:28,verticalOrigin:Cesium.VerticalOrigin.CENTER,disableDepthTestDistance:Number.POSITIVE_INFINITY},
        point:{pixelSize:d.leader?9:6,color:Cesium.Color.fromCssColorString(color),outlineColor:Cesium.Color.WHITE,outlineWidth:1,disableDepthTestDistance:Number.POSITIVE_INFINITY},
        label:{text:d.name||("UAV-"+id),font:"bold 11px sans-serif",fillColor:Cesium.Color.WHITE,outlineColor:Cesium.Color.BLACK,outlineWidth:3,style:Cesium.LabelStyle.FILL_AND_OUTLINE,verticalOrigin:Cesium.VerticalOrigin.BOTTOM,pixelOffset:new Cesium.Cartesian2(0,-20),disableDepthTestDistance:Number.POSITIVE_INFINITY}
      });
      e.cameraRay=viewer.entities.add({
        polyline:{positions:[pos,pos],width:d.leader?3:2,material:Cesium.Color.fromCssColorString(color).withAlpha(0.55),clampToGround:false,disableDepthTestDistance:Number.POSITIVE_INFINITY}
      });
      droneEntities.set(id,e);
    }else{
      e.position=pos;
      e.billboard.image=droneSvg(color);
      e.billboard.width=d.leader?34:28; e.billboard.height=d.leader?34:28;
      e.point.pixelSize=d.leader?9:6;
    }
    // Short forward camera/flight direction ray. This makes the UAV orientation
    // visible instead of looking like a plain dot.
    const lookDistance=35;
    const end=Cesium.Cartesian3.fromDegrees(
      lon + Math.cos(heading)*lookDistance/111320,
      lat + Math.sin(heading)*lookDistance/111320,
      alt
    );
    if(e.cameraRay){
      e.cameraRay.polyline.positions=[pos,end];
      e.cameraRay.polyline.width=d.leader?3:2;
    }
    e.label.text=(d.name||("UAV-"+id))+"\n"+String(d.state||"READY")+"\nALT "+alt.toFixed(0)+"m";
  });
  for(const [id,e] of droneEntities){
    if(!seen.has(id)){
      viewer.entities.remove(e);
      if(e.cameraRay) viewer.entities.remove(e.cameraRay);
      droneEntities.delete(id);
    }
  }
}


async function pollController(){
  try{
    const r=await fetch("/command.json?t="+Date.now(),{cache:"no-store"});
    if(!r.ok) return;
    const data=await r.json();
    if(Array.isArray(data.drones)) updateDrones(data.drones);
    if(data.camera_follow && data.camera){
      const cam=data.camera;
      const alt=Math.max(12,Number(cam.altitude)||20);
      const heading=Number(cam.heading)||0;
      const camAlt=alt+18;
      viewer.camera.setView({
        destination:Cesium.Cartesian3.fromDegrees(Number(cam.longitude),Number(cam.latitude),camAlt),
        orientation:{heading:heading,pitch:Cesium.Math.toRadians(-14),roll:0}
      });
    }
    if(data.command==="TAKEOFF" || data.command==="START_OPERATION") status("Swarm active • "+(data.drones||[]).length+" UAV(s) airborne");
    if(data.command==="CAMERA_ON") status("<b>DRONE CAMERA LIVE</b> • Following selected UAV");
  }catch(_){ }
}

async function loadOsmBuildings(){
  try{
    status("Loading OpenStreetMap 3D building footprints…");
    const response = await fetch("/buildings.json", {cache:"no-store"});
    if(!response.ok) throw new Error("Building service HTTP "+response.status);
    const data = await response.json();
    let count=0;
    (data.elements||[]).forEach((way)=>{
      if(!way.geometry || way.geometry.length<4 || !way.tags || !way.tags.building) return;
      if(count>=700) return;
      const coords=[];
      way.geometry.forEach(p=>coords.push(Number(p.lon),Number(p.lat)));
      if(coords.length<8) return;
      const tags=way.tags;
      let height=parseFloat(String(tags.height||"").replace(/[^0-9.]/g,""));
      if(!Number.isFinite(height)||height<3||height>250){
        const levels=parseFloat(tags["building:levels"]||"3");
        height=Math.max(8,Math.min(120,(Number.isFinite(levels)?levels:3)*3.2));
      }
      let minHeight=parseFloat(String(tags.min_height||"0").replace(/[^0-9.]/g,""));
      if(!Number.isFinite(minHeight)) minHeight=0;
      const hue=(count%5);
      const shades=["#7893a6","#8da2b2","#687f91","#9aa9b5","#62788b"];
      viewer.entities.add({
        name:tags.name||("OSM building "+way.id),
        polygon:{
          hierarchy:Cesium.Cartesian3.fromDegreesArray(coords),
          height:minHeight,
          extrudedHeight:minHeight+height,
          material:Cesium.Color.fromCssColorString(shades[hue]).withAlpha(0.88),
          outline:true,
          outlineColor:Cesium.Color.fromCssColorString("#d7e5ef").withAlpha(0.7),
          closeTop:true,
          closeBottom:true
        }
      });
      count++;
    });
    if(count>0){
      status("3D map ready • "+count+" OpenStreetMap building models loaded");
      return count;
    }
    throw new Error("No building footprints returned for this map area");
  }catch(e){
    console.warn("OSM building footprints unavailable:",e);
    addIllustrativeBuildings();
    status("3D globe + OSM map ready • illustrative 3D buildings (OSM building data unavailable)");
    return 0;
  }
}

function addIllustrativeBuildings(){
  // Offline fallback geometry for a reliable classroom demonstration.
  // Synthetic visualization objects, NOT surveyed GIS buildings.
  const baseLon=-74.0060, baseLat=40.7128;
  const heights=[28,46,72,35,95,58,118,42,84,64,32,105];
  const rows=5, cols=7;
  let n=0;
  for(let r=0;r<rows;r++){
    for(let c=0;c<cols;c++){
      const lon=baseLon+(c-3)*0.00034;
      const lat=baseLat+(r-2)*0.00027;
      const halfLon=0.000105+((r+c)%3)*0.000012;
      const halfLat=0.000075+((r*2+c)%3)*0.000010;
      const h=heights[(r*cols+c)%heights.length];
      const ring=[lon-halfLon,lat-halfLat,lon+halfLon,lat-halfLat,
                  lon+halfLon,lat+halfLat,lon-halfLon,lat+halfLat];
      const palette=["#71899c","#879caf","#60798e","#9aabba","#526f84"];
      viewer.entities.add({
        name:"Illustrative demo building (synthetic, not real GIS)",
        polygon:{
          hierarchy:Cesium.Cartesian3.fromDegreesArray(ring),
          height:0,extrudedHeight:h,
          material:Cesium.Color.fromCssColorString(palette[n%palette.length]).withAlpha(0.96),
          outline:true,outlineColor:Cesium.Color.fromCssColorString("#e4f3ff").withAlpha(0.9),
          closeTop:true,closeBottom:true
        }
      });
      n++;
    }
  }
  [
    [-0.00055,0.00010,155],[0.00062,-0.00018,132],
    [0.00005,0.00058,175],[-0.00088,-0.00048,145]
  ].forEach((b,i)=>{
    const lon=baseLon+b[0],lat=baseLat+b[1],w=0.00013,h=0.00010;
    const ring=[lon-w,lat-h,lon+w,lat-h,lon+w,lat+h,lon-w,lat+h];
    viewer.entities.add({
      name:"Illustrative landmark (synthetic, not real GIS)",
      polygon:{
        hierarchy:Cesium.Cartesian3.fromDegreesArray(ring),
        height:0,extrudedHeight:b[2],
        material:Cesium.Color.fromCssColorString(i%2?"#b2c4d2":"#5e7f98").withAlpha(0.98),
        outline:true,outlineColor:Cesium.Color.WHITE.withAlpha(0.95)
      }
    });
  });
  return n+4;
}

async function startMap(){
  try{
    viewer=new Cesium.Viewer("cesiumContainer",{
      animation:false,timeline:false,baseLayerPicker:false,geocoder:true,
      homeButton:true,sceneModePicker:true,navigationHelpButton:true,fullscreenButton:true,
      imageryProvider:false,
      terrainProvider:new Cesium.EllipsoidTerrainProvider(),
      sceneMode:Cesium.SceneMode.SCENE3D
    });
    viewer.scene.globe.enableLighting=true;
    viewer.scene.globe.depthTestAgainstTerrain=false;
    viewer.scene.screenSpaceCameraController.enableTilt=true;
    // Keep public OSM imagery as a fallback if Cesium Ion is unavailable.
    let fallbackImageryLayer = null;
    const osm = new Cesium.UrlTemplateImageryProvider({
      url:"https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      credit:"© OpenStreetMap contributors",
      maximumLevel:19
    });
    fallbackImageryLayer = viewer.imageryLayers.addImageryProvider(osm);

    if (Cesium.Ion.defaultAccessToken) {
      try {
        status("Loading Cesium World Terrain…");
        const terrain = await Cesium.createWorldTerrainAsync({
          requestVertexNormals:true, requestWaterMask:true
        });
        viewer.terrainProvider = terrain;
        console.info("Cesium World Terrain loaded.");
      } catch (e) {
        console.warn("World Terrain unavailable; retaining ellipsoid terrain:", e);
      }
      try {
        status("Loading Cesium World Imagery…");
        const imagery = await Cesium.createWorldImageryAsync();
        viewer.imageryLayers.addImageryProvider(imagery);
        if (fallbackImageryLayer) {
          viewer.imageryLayers.remove(fallbackImageryLayer, true);
          fallbackImageryLayer = null;
        }
        console.info("Cesium World Imagery loaded.");
      } catch (e) {
        console.warn("Ion imagery unavailable; retaining OSM imagery:", e);
      }
    } else {
      console.warn("CESIUM_ION_TOKEN is not set; using OSM fallback services.");
      status("No Ion token • using OpenStreetMap fallback");
    }

    viewer.scene.morphTo3D(0);
    viewer.camera.flyTo({
      destination:Cesium.Cartesian3.fromDegrees(-74.0060,40.7128,1050),
      orientation:{heading:Cesium.Math.toRadians(0),pitch:Cesium.Math.toRadians(-52),roll:0},
      duration:2.2
    });

    let realBuildingCount = 0;
    let ionBuildingsLoaded = false;
    if (Cesium.Ion.defaultAccessToken) {
      try {
        status("Loading Cesium OSM 3D Buildings…");
        const buildings = await Cesium.createOsmBuildingsAsync();
        viewer.scene.primitives.add(buildings);
        ionBuildingsLoaded = true;
        console.info("Cesium OSM 3D Buildings loaded.");
      } catch (e) {
        console.warn("Ion OSM Buildings unavailable; trying Overpass fallback:", e);
      }
    }
    if (!ionBuildingsLoaded) {
      realBuildingCount = await loadOsmBuildings();
    }
    const handler=new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
    handler.setInputAction(async function(click){
      try{
        const scene=viewer.scene, picked=scene.pick(click.position);
        let position=null;
        if(scene.pickPositionSupported&&picked){try{position=scene.pickPosition(click.position);}catch(_){}}
        if(!position){const ray=viewer.camera.getPickRay(click.position);if(ray)position=scene.globe.pick(ray,scene);}
        if(!position){status("Could not determine that map position.");return;}
        const carto=Cesium.Cartographic.fromCartesian(position);
        let kind="LOCATION",name="Map location";
        if(picked&&picked.id&&picked.id.name){kind="BUILDING";name=picked.id.name;}
        await sendSelection(kind,carto,name);
      }catch(e){console.error(e);status("Map selection error: "+String(e.message||e));}
    },Cesium.ScreenSpaceEventType.LEFT_CLICK);
    if(ionBuildingsLoaded){
      status("3D map ready • Cesium Ion OSM 3D Buildings loaded");
    }else if(realBuildingCount > 0){
      status("3D map ready • "+realBuildingCount+" real OSM building footprints (Overpass)");
    }else{
      status("3D map ready • local illustrative 3D buildings • online building data unavailable");
    }
  }catch(e){
    console.error("Cesium startup error:",e);
    status("Cesium startup error • "+String(e.message||e));
  }
}
startMap();
setInterval(pollController,300);
</script>
</body>
</html>
"""
HTML = HTML.replace("__CESIUM_ION_TOKEN__", json.dumps(CESIUM_TOKEN))

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path=self.path.split("?",1)[0]
        if path in ("/","/index.html"):
            data=HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path=="/command.json":
            try:
                with open(COMMAND_FILE,"r",encoding="utf-8") as f:
                    data=f.read()
            except (OSError,TypeError):
                data='{"command":"NONE","drones":[]}'
            raw=data.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif path=="/buildings.json":
            # Fetch a small OSM building footprint area around the default demo city.
            # This does not use Cesium Ion. The browser receives ordinary OSM way geometry.
            query='[out:json][timeout:20];(way["building"](40.704,-74.018,40.721,-73.991););out tags geom;'
            payload=json.dumps({"elements":[]}).encode("utf-8")
            try:
                req=urllib.request.Request(
                    "https://overpass-api.de/api/interpreter",
                    data=urllib.parse.urlencode({"data":query}).encode("utf-8"),
                    headers={"Content-Type":"application/x-www-form-urlencoded; charset=UTF-8",
                             "User-Agent":"MultiUAVResearchDemo/1.0"},
                    method="POST")
                with urllib.request.urlopen(req,timeout=25) as response:
                    payload=response.read()
            except Exception as exc:
                print("OSM Overpass building data unavailable:",exc)
            self.send_response(200)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        else:
            self.send_response(404)
            self.end_headers()
    def log_message(self,*args):
        pass

def free_port():
    for port in range(START_PORT,START_PORT+40):
        try:
            with socketserver.TCPServer((HOST,port),None):
                return port
        except OSError:
            pass
    raise RuntimeError("No free local port.")

class Api:
    def __init__(self,path):
        self.path=path
    def save_selection(self,data):
        data=dict(data or {})
        data["selection_id"]=str(time.time_ns())
        tmp=self.path+".tmp"
        with open(tmp,"w",encoding="utf-8") as f:
            json.dump(data,f)
        os.replace(tmp,self.path)
        return True

class Embedder:
    def __init__(self,parent_hwnd):
        self.parent_hwnd=parent_hwnd
        self.child_hwnd=None
    def handle(self,window):
        h=window.native.Handle
        self.child_hwnd=int(h.ToInt64() if hasattr(h,"ToInt64") else h.ToInt32() if hasattr(h,"ToInt32") else h)
        style=int(GetWindowLong(self.child_hwnd,GWL_STYLE))
        style &= ~(WS_CAPTION|WS_THICKFRAME|WS_MINIMIZEBOX|WS_MAXIMIZEBOX|WS_SYSMENU|WS_BORDER|WS_DLGFRAME)
        style |= WS_CHILD|WS_VISIBLE
        SetWindowLong(self.child_hwnd,GWL_STYLE,style)
        ex=int(GetWindowLong(self.child_hwnd,GWL_EXSTYLE))
        ex &= ~WS_EX_APPWINDOW
        ex |= WS_EX_TOOLWINDOW
        SetWindowLong(self.child_hwnd,GWL_EXSTYLE,ex)
        SetParent(self.child_hwnd,self.parent_hwnd)
        self.resize()
    def resize(self):
        if not self.child_hwnd or not IsWindow(self.child_hwnd): return
        rect=ctypes.wintypes.RECT()
        GetClientRect(self.parent_hwnd,ctypes.byref(rect))
        width=max(1,rect.right-rect.left)
        height=max(1,rect.bottom-rect.top)
        MoveWindow(self.child_hwnd,0,0,width,height,True)
        ShowWindow(self.child_hwnd,5)

    def keep_filling_host(self):
        while self.child_hwnd and IsWindow(self.child_hwnd):
            try:
                self.resize()
            except Exception:
                pass
            time.sleep(0.15)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--parent-hwnd",required=True,type=int)
    parser.add_argument("--selection-file",required=True)
    parser.add_argument("--command-file",required=True)
    args=parser.parse_args()

    if CESIUM_TOKEN:
        print("Cesium Ion token detected (value hidden).")
    else:
        print("NOTICE: CESIUM_ION_TOKEN is not set; OSM fallback mode will be used.")

    global COMMAND_FILE
    COMMAND_FILE=os.path.abspath(args.command_file)

    if os.name!="nt":
        raise SystemExit("Windows is required.")

    port=free_port()
    server=socketserver.ThreadingTCPServer((HOST,port),Handler)
    server.daemon_threads=True
    threading.Thread(target=server.serve_forever,daemon=True).start()

    embedder=Embedder(args.parent_hwnd)
    api=Api(os.path.abspath(args.selection_file))

    window=webview.create_window(
        "AI Drone 3D Map",
        f"http://{HOST}:{port}/",
        js_api=api,
        width=1200,height=800,min_size=(400,300),
        resizable=False,hidden=True,text_select=False,
        background_color="#07131e"
    )

    # No before_show subscription. The installed pywebview build in the
    # user's traceback invokes that event without the window argument.
    def embed_at_start(win):
        # pywebview may invoke the start callback before the native HWND
        # has been created. Wait for it instead of accessing None.
        deadline = time.time() + 20.0
        while time.time() < deadline:
            native = getattr(win, "native", None)
            if native is not None and getattr(native, "Handle", None) is not None:
                embedder.handle(win)
                threading.Thread(target=embedder.keep_filling_host, daemon=True).start()
                return
            time.sleep(0.1)
        raise RuntimeError("pywebview native window handle was not created within 20 seconds.")

    try:
        webview.start(embed_at_start,args=(window,),gui="edgechromium",debug=False)
    finally:
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass

if __name__=="__main__":
    main()
