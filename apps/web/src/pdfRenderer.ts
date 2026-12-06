import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import rendererUrl from 'pdfjs-dist/build/pdf.renderer.min.mjs?url';
export type {PDFDocumentProxy,PDFDocumentLoadingTask,RenderTask} from 'pdfjs-dist';
export async function openPdf(data:Uint8Array){
 const pdf=await import('pdfjs-dist');
 pdf.GlobalWorkerOptions.workerSrc=workerUrl;
 pdf.GlobalWorkerOptions.rendererSrc=rendererUrl;
 return pdf.getDocument({data,cMapUrl:'/pdfjs/cmaps/',cMapPacked:true,standardFontDataUrl:'/pdfjs/standard_fonts/',wasmUrl:'/pdfjs/wasm/',useSystemFonts:true,enableXfa:false,maxImageSize:16_000_000,canvasMaxAreaInBytes:16_000_000});
}
