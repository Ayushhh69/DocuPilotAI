import type {ReactNode} from 'react';
import {ArrowRight,ArrowUpRight,Check,Copy,FileCheck2,FileText,FolderOpen,Layers3,ScanLine,ShieldCheck,Table2,Users} from 'lucide-react';
import './welcome.css';
import './interactions.css';
import './dusk.css';
import HeroBackdrop from './HeroBackdrop';
import WorkflowTour from './WorkflowTour';
import {SampleReview,TimeValueCalculator,HandoffStory} from './ProductExperience';
export type CustomerType='accounting'|'distribution'|'finance';
export const audiences={
 accounting:{label:'Accounting firms',headline:'Review client invoices side by side.',description:'Client PDFs and review spreadsheets can quickly get mixed up. Keep each client in a separate workspace, check extracted details beside their source, and export approved records.',workspace:'Client invoice workspace',frictions:['Files mixed across clients','The same details copied again','Unclear review handoffs']},
 distribution:{label:'Distributors',headline:'Get supplier bills ready for review.',description:'Different supplier formats, phone scans, and totals that need a second look. Bring those files into one review queue, check the original, and hand off approved CSV or Excel data.',workspace:'Supplier invoice queue',frictions:['Bills in different layouts','Amounts that need checking','Possible repeat supplier bills']},
 finance:{label:'Finance teams',headline:'Spend less time retyping invoices.',description:'Names, dates and totals move from supplier PDFs into a spreadsheet, one field at a time. DocuPilot pulls invoice details into a draft your team can check beside the original.',workspace:'Finance review workspace',frictions:['Rekeying PDFs into sheets','Switching between files and figures','Keeping track of approved exports']},
};
const problems=[
 {icon:Copy,pain:'Retyping the same details',situation:'An invoice arrives as a PDF or a scan. Someone still has to enter the supplier, date, invoice number and amounts into a sheet.',solution:'Start with a draft to review.',help:'Upload the file and review the extracted fields and detected rows. Fill in missing details and correct anything the extraction missed.'},
 {icon:ScanLine,pain:'Checking a number you’re unsure about',situation:'An unclear scan, a mistyped total or a repeat bill can mean opening the original again and checking the work twice.',solution:'Keep the evidence beside the details.',help:'Use original-page highlights, amount checks and possible-duplicate comparisons to decide what needs a closer look.'},
 {icon:FolderOpen,pain:'Keeping clients and handoffs separate',situation:'When invoices and spreadsheets are spread across folders, it gets harder to keep each client’s files and review activity together.',solution:'Give each workspace its own trail.',help:'Separate client workspaces and member roles keep the work together. Download approved data with its originals and review report in one handoff pack.'},
];
export default function Welcome({children,audience,onAudience,audienceDisabled=false,previewOnly=false}:{children:ReactNode;audience:CustomerType;onAudience:(type:CustomerType)=>void;audienceDisabled?:boolean;previewOnly?:boolean}){
 const content=audiences[audience];
 const publicTour=previewOnly||window.location.pathname==='/welcome';
 return <div className={`welcome-page dusk-welcome ${publicTour?"dusk-tour":"dusk-signin"}`}><HeroBackdrop/>
  <header className="welcome-header"><a className="brand" href="/welcome" aria-label="DocuPilot home"><span className="brand-mark"><FileText size={22}/></span>DocuPilot<span className="ai">AI</span></a><nav aria-label="Product information"><a href="#try-it">Try the sample</a><a href="#workflow">How it helps</a><a href="#handoff">Handoff packs</a></nav><a className="welcome-access-link" href="#workspace-access">{previewOnly?'About this demo':'Workspace access'}<ArrowUpRight size={15}/></a></header>
  <main>
   <div className="welcome-hero"><div className="welcome-content"><section className="welcome-story" aria-label="Invoice work for your team">

    <h1 key={audience}>{content.headline}</h1><p className="welcome-description">{content.description}</p>
    <div className="audience-tabs" role="group" aria-label="Choose your team type">{(Object.keys(audiences) as CustomerType[]).map(key=><button type="button" key={key} disabled={audienceDisabled} aria-pressed={key===audience} onClick={()=>onAudience(key)}>{audiences[key].label}</button>)}</div>
    <ul className="welcome-frictions" key={audience+'-frictions'} aria-label="Common invoice frustrations">{content.frictions.map(item=><li key={item}><span aria-hidden="true"/>{item}</li>)}</ul>
    <a className="welcome-try-link" href="#try-it">Try a sample review<ArrowRight size={16}/></a><small className="welcome-try-note">No sign-up. No upload. Correct a draft and take away its CSV.</small>
    <div className="welcome-benefits"><span><Check size={14}/>PDF, JPEG, PNG & WebP</span><span><Check size={14}/>CSV, Excel & handoff packs</span><span><Check size={14}/>Separate client workspaces</span></div>
   </section><div className="dusk-review-preview"><div className="welcome-preview" aria-label="Illustrative invoice review"><div className="preview-top"><span><Layers3 size={15}/>{content.workspace}</span><small>Sample invoice</small></div>
     <div className="preview-document"><span className="preview-paper"><FileText size={26}/></span><div><strong>Supplier invoice.pdf</strong><small>A draft to check, before it becomes a spreadsheet.</small></div><span className="badge review_required">Needs review</span></div>
     <div className="dusk-source-pair"><div className="dusk-invoice" aria-label="Original invoice excerpt"><strong>Cedar Office Supplies</strong><span>Invoice INV-1042</span><dl><div><dt>Office supplies</dt><dd>₹1,000.00</dd></div><div><dt>Tax</dt><dd>₹180.00</dd></div><div className="dusk-invoice-total"><dt>Total</dt><dd>₹1,180.00</dd></div></dl></div><div className="preview-fields"><div><small>Supplier</small><strong>Cedar Office Supplies</strong><Check size={13}/></div><div><small>Invoice number</small><strong>INV-1042</strong><Check size={13}/></div><div className="preview-check-row"><small>Invoice total</small><strong>₹1,180.00</strong><a href="#try-it">Check original<ScanLine size={12}/></a></div></div></div>
     <div className="preview-bottom"><span><Users size={14}/>Your team checks the original.</span><span><ShieldCheck size={14}/>Approved data can be exported.</span></div>
    </div>
   </div>{!publicTour&&(<div className="welcome-account" id="workspace-access" tabIndex={-1}>{children}<p className="welcome-account-note"><ShieldCheck size={13}/>Your team reviews the details before an export.<br/>No invoice is sent to an external AI provider.</p></div>)}</div>
   </div><SampleReview previewOnly={previewOnly}/>
   <section className="welcome-problems" id="problems" aria-labelledby="invoice-problems-heading"><div className="welcome-section-heading"><h2 id="invoice-problems-heading">The invoice is here.<br/>The usable data still needs work.</h2><p>DocuPilot gives the copying, checking and handoff a place to happen.</p></div><div className="welcome-problem-grid">{problems.map(({icon:Icon,pain,situation,solution,help})=><article key={pain}><div className="welcome-pain-icon"><Icon size={21}/></div><h3>{pain}</h3><p>{situation}</p><div className="welcome-solution"><h4>{solution}</h4><p>{help}</p></div></article>)}</div></section>
   <WorkflowTour/>
   <HandoffStory previewOnly={previewOnly}/>
   <TimeValueCalculator/>
   {publicTour&&<section className="dusk-access-band"><div className="welcome-account" id="workspace-access" tabIndex={-1}>{children}<p className="welcome-account-note"><ShieldCheck size={13}/>Your team reviews the details before an export.<br/>No invoice is sent to an external AI provider.</p></div></section>}
   <div className="welcome-final-note"><span><ShieldCheck size={19}/><strong>Built to help you check, not skip the review.</strong></span><p>Extraction can miss details. Your team verifies the original and decides what is ready to approve.</p><a href={previewOnly?'#try-it':'#workspace-access'}>{previewOnly?'Try a sample invoice':'Start with your next invoice'}<ArrowRight size={16}/></a></div>
  </main><footer className="welcome-footer"><span>DocuPilot AI · Less retyping. A clearer review.</span><span>Invoice preparation and review. Decisions stay with your team.</span></footer>
 </div>;
}
