import { useState, useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams, useNavigate } from "react-router-dom";
import { api, queryString } from "../../services/api";
import { useAuth } from "../../app/AuthContext";
import { Button } from "../../components/ui/Button";
import { Modal } from "../../components/ui/Modal";

export const contactStatuses = {new:"Mới", contacting:"Đang tư vấn", appointment:"Đã hẹn", done:"Hoàn tất", uninterested:"Không quan tâm", spam:"Spam", converted:"Đã chuyển thành hội viên"};
const sources = {manual:"Nhập thủ công", trial_popup:"Popup tập thử", contact_form:"Form liên hệ"};
const services = {unspecified:"Chưa xác định", gym:"Gym", pt:"PT", yoga:"Yoga", steptok:"Steptok", dancekid:"Dancekid"};
const when = v => v ? new Date(v).toLocaleString("vi-VN") : "—";

function Detail({id, close, employees, refresh}) {
  const {user} = useAuth();
  const navigate = useNavigate();
  const query = useQuery({queryKey:["contact",id], queryFn:()=>api("/api/contacts/"+id),refetchOnWindowFocus:false});
  const [form,setForm] = useState(null), [note,setNote] = useState(""), [error,setError] = useState(""), [busy,setBusy] = useState(false);
  useEffect(()=>{if(query.data) setForm({...query.data});},[query.data]);
  const act = async (suffix, method, body) => {
    setBusy(true); setError("");
    try {
      const result = await api("/api/contacts/"+id+suffix,{method,body:{version:form.version,...body}});
      setForm(result); setNote(""); refresh(); await query.refetch();
    } catch(e) { setError(e.message); } finally {setBusy(false);}
  };
  const change = (key,value)=>setForm({...form,[key]:value});
  return <Modal open onClose={close} size="lg" dirty={!!note || (!!form && JSON.stringify(form)!==JSON.stringify(query.data))} title="Chi tiết liên hệ">
    <div className="modal-body space-y-4">
      {query.isLoading && <p>Đang tải…</p>}
      {query.isError && <Button onClick={()=>query.refetch()}>Tải lại</Button>}
      {error && <p role="alert" className="text-red-700">{error} <button onClick={()=>query.refetch()}>Tải lại dữ liệu</button></p>}
      {form && <>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={e=>{e.preventDefault();act("","PATCH",{name:form.name,phone:form.phone,email:form.email,status:form.status,salesEmployeeId:form.salesEmployeeId||null,followUpAt:form.followUpAt||null});}}>
          {["name","phone","email"].map((key,i)=><label key={key}>{["Họ tên","Điện thoại","Email"][i]}<input className="input w-full" value={form[key]} onChange={e=>change(key,e.target.value)} required={key!=="email"} maxLength={key==="name"?100:key==="email"?254:20}/></label>)}
          <label>Trạng thái<select className="input w-full" value={form.status} onChange={e=>change("status",e.target.value)}>{Object.entries(contactStatuses).filter(([k])=>k!=="converted"||form.status==="converted").map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
          <label>Sale phụ trách<select className="input w-full" value={form.salesEmployeeId||""} onChange={e=>change("salesEmployeeId",e.target.value)}><option value="">Chưa phân công</option>{employees.map(e=><option key={e.id} value={e.id}>{e.name}</option>)}</select></label>
          <label>Hẹn liên hệ lại<input className="input w-full" type="datetime-local" value={form.followUpAt ? new Date(new Date(form.followUpAt).getTime()-new Date(form.followUpAt).getTimezoneOffset()*60000).toISOString().slice(0,16):""} onChange={e=>change("followUpAt",e.target.value?new Date(e.target.value).toISOString():null)}/></label>
          <Button type="submit" disabled={busy||!!form.deletedAt}>Lưu thay đổi</Button>
        </form>
        <div className="flex flex-wrap gap-2">
          {form.customerId ? <Button onClick={()=>navigate("/members/"+form.customerId)}>Xem hội viên</Button> : !form.deletedAt && form.status!=="spam" && <Button onClick={()=>navigate("/members?create=1&contactId="+id)}>Chuyển thành hội viên</Button>}
          {["admin","manager"].includes(user.role) && <Button disabled={busy} onClick={()=>{if(window.confirm(form.deletedAt?"Khôi phục liên hệ?":"Đưa liên hệ vào thùng rác?")) act(form.deletedAt?"/restore":"",form.deletedAt?"POST":"DELETE",{});}}>{form.deletedAt?"Khôi phục":"Đưa vào thùng rác"}</Button>}
        </div>
        <form className="space-y-2" onSubmit={e=>{e.preventDefault();act("/notes","POST",{note});}}>
          <label>Ghi chú tư vấn<textarea className="input w-full" value={note} maxLength={4000} required onChange={e=>setNote(e.target.value)}/></label>
          <Button disabled={busy}>Thêm ghi chú</Button>
        </form>
        <h3 className="font-semibold">Các lần đăng ký ({form.submissions.length})</h3>
        {form.submissions.map(s=><article className="rounded border p-3 space-y-1" key={s.id}>
          <strong>{when(s.createdAt)} · {sources[s.source]}</strong>
          <p>{s.name} · {s.phone} · {s.email}</p><p>{services[s.service]} — {s.message||"Không có lời nhắn"}</p>
        </article>)}
        <h3 className="font-semibold">Lịch sử xử lý</h3>
        {form.activities.map(a=><article className="rounded border p-3 text-sm" key={a.id}>
          <strong>{when(a.createdAt)} · {a.actor} · {({submission:"Nhận đăng ký",update:"Cập nhật",note:"Ghi chú",convert:"Chuyển hội viên",delete:"Đưa vào thùng rác",restore:"Khôi phục"})[a.action]}</strong>
          {a.details.note && <p className="whitespace-pre-wrap">{a.details.note}</p>}
          {a.details.before && <ul>{Object.keys(a.details.after).filter(k=>!["version"].includes(k)&&a.details.before[k]!==a.details.after[k]).map(k=><li key={k}>{({name:"Tên",phone:"Điện thoại",email:"Email",status:"Trạng thái",salesEmployeeId:"Sale",followUpAt:"Hẹn lại",deletedAt:"Thùng rác"})[k]||k}: {String(a.details.before[k]??"—")} → {String(a.details.after[k]??"—")}</li>)}</ul>}
          {a.details.customerId && <p>Hội viên #{a.details.customerId} · {a.details.phone} {a.details.duplicatePhoneReason && "· Lý do: "+a.details.duplicatePhoneReason}</p>}
        </article>)}
      </>}
    </div>
  </Modal>;
}

export function ContactsPage() {
  const [params,setParams] = useSearchParams();
  const client = useQueryClient();
  const [error,setError]=useState(""), [creating,setCreating]=useState(false), [busy,setBusy]=useState(false);
  const empty=()=>({requestId:crypto.randomUUID(),name:"",phone:"",email:"",message:"",service:"unspecified"});
  const [draft,setDraft]=useState(empty);
  const filter=(k,v)=>setParams(p=>{const n=new URLSearchParams(p);v?n.set(k,v):n.delete(k);n.delete("page");return n;});
  const query=useQuery({queryKey:["contacts",params.toString()],queryFn:()=>api("/api/contacts?"+params),refetchInterval:30000});
  const options=useQuery({queryKey:["member-options"],queryFn:()=>api("/api/members/options")});
  const employees=options.data?.salesEmployees||[];
  const refresh=()=>{client.invalidateQueries({queryKey:["contacts"]});client.invalidateQueries({queryKey:["alerts"]});client.invalidateQueries({queryKey:["contact-summary"]});};
  return <div className="space-y-4">
    <div className="flex flex-wrap gap-3 items-center justify-between"><h1 className="text-2xl font-bold">Danh sách liên hệ</h1><Button onClick={()=>{setDraft(empty());setCreating(true);}}>Thêm liên hệ</Button></div>
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <input aria-label="Tìm liên hệ" placeholder="Tên, điện thoại, email" className="input" value={params.get("q")||""} onChange={e=>filter("q",e.target.value)}/>
      {[["status","Mọi trạng thái",contactStatuses],["source","Mọi nguồn",sources],["serviceCode","Mọi dịch vụ",services],["salesEmployeeId","Mọi sale",Object.fromEntries(employees.map(e=>[e.id,e.name]))]].map(([k,label,opts])=><select aria-label={label} key={k} className="input" value={params.get(k)||""} onChange={e=>filter(k,e.target.value)}><option value="">{label}</option>{Object.entries(opts).map(([v,t])=><option key={v} value={v}>{t}</option>)}</select>)}
      <label>Từ ngày<input className="input" type="date" value={params.get("dateFrom")||""} onChange={e=>filter("dateFrom",e.target.value)}/></label>
      <label>Đến ngày<input className="input" type="date" value={params.get("dateTo")||""} onChange={e=>filter("dateTo",e.target.value)}/></label>
      <label><input type="checkbox" checked={params.get("overdue")==="true"} onChange={e=>filter("overdue",e.target.checked?"true":"")}/> Đến hạn liên hệ</label>
      <label><input type="checkbox" checked={params.get("trash")==="true"} onChange={e=>filter("trash",e.target.checked?"true":"")}/> Thùng rác</label>
    </div>
    {query.isError && <p role="alert">Không tải được dữ liệu. <button onClick={()=>query.refetch()}>Thử lại</button></p>}
    <div className="overflow-x-auto rounded border"><table className="w-full text-left text-sm"><thead><tr>{["Khách liên hệ","Dịch vụ / nguồn","Trạng thái","Sale","Lần gửi","Nhận gần nhất","Hẹn lại"].map(t=><th className="p-3" key={t}>{t}</th>)}</tr></thead><tbody>
      {(query.data?.items||[]).map(r=><tr key={r.id} className="border-t"><td className="p-3"><button className="text-blue-700 text-left" onClick={()=>filter("contact",r.id)}><strong>{r.name}</strong><br/>{r.phone}</button></td><td className="p-3">{services[r.service]}<br/>{sources[r.source]}</td><td className="p-3">{contactStatuses[r.status]}</td><td className="p-3">{employees.find(e=>e.id===r.salesEmployeeId)?.name||"Chưa phân công"}</td><td className="p-3">{r.submissionCount}</td><td className="p-3">{when(r.receivedAt)}</td><td className="p-3">{when(r.followUpAt)}</td></tr>)}
    </tbody></table></div>
    {!query.isLoading&&!query.data?.items.length&&<p>Chưa có liên hệ phù hợp.</p>}
    <div className="flex gap-3 items-center"><span>{query.data?.total||0} liên hệ</span><Button disabled={Number(params.get("page")||1)<=1} onClick={()=>setParams(p=>{p.set("page",String(Number(p.get("page")||1)-1));return p;})}>Trước</Button><span>Trang {params.get("page")||1}</span><Button disabled={Number(params.get("page")||1)*20>=(query.data?.total||0)} onClick={()=>setParams(p=>{p.set("page",String(Number(p.get("page")||1)+1));return p;})}>Sau</Button></div>
    {params.get("contact")&&<Detail key={params.get("contact")} id={params.get("contact")} close={()=>filter("contact","")} employees={employees} refresh={refresh}/>}
    <Modal open={creating} onClose={()=>setCreating(false)} title="Thêm liên hệ">
      <form className="modal-body space-y-3" onSubmit={async e=>{e.preventDefault();setBusy(true);setError("");try{await api("/api/contacts",{method:"POST",body:draft});setCreating(false);refresh();}catch(e){setError(e.message);}finally{setBusy(false);}}}>
        {error&&<p role="alert">{error}</p>}
        {["name","phone","email","message"].map((k,i)=><label className="block" key={k}>{["Họ tên","Điện thoại","Email","Lời nhắn"][i]}<input className="input w-full" required={i<2} value={draft[k]} onChange={e=>setDraft({...draft,requestId:crypto.randomUUID(),[k]:e.target.value})}/></label>)}
        <label>Dịch vụ<select className="input w-full" value={draft.service} onChange={e=>setDraft({...draft,requestId:crypto.randomUUID(),service:e.target.value})}>{Object.entries(services).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
        <Button disabled={busy}>Lưu liên hệ</Button>
      </form>
    </Modal>
  </div>;
}
