export type Evidence={page:number;text:string;bbox:number[]|null;display_bbox?:number[]|null;source?:'native'|'ocr'};
export type EvidenceSelection={field:string;label:string;evidence:Evidence;requestId:number};
export type PageGeometry={width:number;height:number;rotation:number};
export type Region=[number,number,number,number];
function valid(box:unknown):box is number[]{return Array.isArray(box)&&box.length===4&&box.every(value=>typeof value==='number'&&Number.isFinite(value))&&box[2]>box[0]&&box[3]>box[1];}
function clipped(box:number[]):Region|null{const result=box.map(value=>Math.max(0,Math.min(1,value))) as Region;return result[2]>result[0]&&result[3]>result[1]?result:null;}
export function evidenceRegion(evidence:Evidence,geometry?:PageGeometry):Region|null{
 if(valid(evidence.display_bbox))return clipped(evidence.display_bbox);
 if(!geometry||!valid(evidence.bbox)||geometry.width<=0||geometry.height<=0)return null;
 const [left,top,right,bottom]=evidence.bbox;
 const [x0,y0,x1,y1]=[left/geometry.width,top/geometry.height,right/geometry.width,bottom/geometry.height];
 const rotation=((geometry.rotation%360)+360)%360;
 if(rotation===90)return clipped([1-y1,x0,1-y0,x1]);
 if(rotation===180)return clipped([1-x1,1-y1,1-x0,1-y0]);
 if(rotation===270)return clipped([y0,1-x1,y1,1-x0]);
 return rotation===0?clipped([x0,y0,x1,y1]):null;
}
