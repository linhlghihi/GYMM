import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { addDays, format } from "date-fns";
import {
  BookmarkPlus,
  CalendarPlus,
  CreditCard,
  Plus,
  RotateCcw,
  ScanFace,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { api, queryString } from "../../services/api";
import { notify } from "../../services/notify";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import { PageHeader } from "../../components/common/PageHeader";
import { SearchInput } from "../../components/common/SearchInput";
import { Button } from "../../components/ui/Button";
import { DataTable } from "../../components/ui/DataTable";
import { Field, Input, Select, Textarea } from "../../components/ui/Form";
import { Modal } from "../../components/ui/Modal";
import { DateInput, DateOfBirthInput, MoneyInput, NumberUnitInput, PhoneInput } from "../../components/ui/SmartInputs";
import { SearchableSelect } from "../../components/ui/SearchableSelect";
import { Pagination } from "../../components/ui/Pagination";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { MemberQuickDrawer } from "./MemberQuickDrawer";
import { DahIdentityLinkModal } from "./DahIdentityLinkModal";
import { useAuth } from "../../app/AuthContext";
import {
  formatPhone,
  initials,
  money,
  normalizePhone,
  dateTime,
  shortDate,
} from "../../utils/format";

const createInitialForm = () => ({
  name: "",
  phone: "",
  email: "",
  gender: "",
  dateOfBirth: "",
  mbsCode: "",
  personUuid: "",
  dahEventId: "",
  dahIdentityName: "",
  dahIdentityImageData: "",
  dahIdentityTime: "",
  salesEmployeeId: "",
  notes: "",
  sourceDayPassId: "",
  sourceDayPassConversionPolicy: "refunded",
  sourceDayPassAmount: 0,
  status: "lead",
  registerMembership: false,
  membership: {
    planId: "",
    startsAt: format(new Date(), "yyyy-MM-dd"),
    expiresAt: "",
    activateNow: true,
    activationDate: "",
    basePrice: 0,
    discountType: "none",
    discountValue: 0,
    discountAmount: 0,
    surchargeAmount: 0,
    pricingNote: "",
    finalPrice: 0,
    paidAmount: 0,
    debtDueDate: "",
    paymentMethod: "cash",
    bankAccountId: "",
  },
});
const initialForm = createInitialForm();
const views = [
  ["all", "Tất cả"],
  ["active", "Đang hoạt động"],
  ["expiring", "Sắp hết hạn"],
  ["debt", "Có công nợ"],
  ["no_pt", "Chưa có PT"],
  ["cancelled", "Hội viên đã hủy"],
];
const statusFilters = {
  all: "Tất cả",
  active: "Đang hoạt động",
  pending: "Chờ kích hoạt",
  expired: "Hết hạn",
  expiring: "Sắp hết hạn",
  frozen: "Bảo lưu",
  inactive: "Tạm ngừng",
  cancelled: "Đã hủy",
};
const paymentStatusFilters = {
  all: "Mọi hạn thanh toán",
  debt: "Có công nợ",
  overdue: "Đến hạn/quá hạn thanh toán",
};
const dayPassConversionPolicyLabels = {
  refunded: "Hoàn tiền",
  deducted: "Khấu trừ vào gói",
};
const planCollator = new Intl.Collator("vi", {
  numeric: true,
  sensitivity: "base",
});

function groupedPlanOptions(plans = []) {
  return [...plans]
    .sort((left, right) => {
      const categoryDiff = planCollator.compare(left.category || "", right.category || "");
      const priceDiff = Number(left.price || 0) - Number(right.price || 0);
      return categoryDiff || priceDiff || planCollator.compare(left.name || "", right.name || "");
    })
    .map((row) => ({
      value: row.id,
      label: row.name,
      group: row.category || "Chưa phân loại",
      meta: `${money(row.price)} · ${row.durationDays} ngày`,
    }));
}

const toMoneyNumber = (value) => Math.max(Number(value || 0), 0);

function memberDebtLines(row) {
  const lines = [];
  const membershipDebt = Number(row.membership?.debtAmount || 0);
  const ptDebt = Number(row.ptDebtAmount || 0);
  if (membershipDebt > 0) {
    lines.push({
      key: "membership",
      label: "Gói",
      amount: membershipDebt,
      dueDate: row.membership?.debtDueDate,
      action: "payment",
    });
  }
  if (ptDebt > 0) {
    lines.push({
      key: "pt",
      label: "PT",
      amount: ptDebt,
      dueDate: row.ptDebtDueDate,
      action: "training",
    });
  }
  return lines;
}

function dueDateState(value) {
  if (!value) return { text: "+ Đặt hạn", overdue: false, missing: true };
  const overdue = new Date(`${value}T23:59:59`) < new Date();
  return {
    text: shortDate(value),
    detail: overdue ? "Quá hạn" : "Chưa đến hạn",
    overdue,
    missing: false,
  };
}

function membershipPricingFor(draft = {}) {
  const basePrice = toMoneyNumber(draft.basePrice);
  const surchargeAmount = toMoneyNumber(draft.surchargeAmount);
  const discountType = ["percent", "amount"].includes(draft.discountType)
    ? draft.discountType
    : "none";
  const discountValue =
    discountType === "percent"
      ? Math.min(toMoneyNumber(draft.discountValue), 100)
      : toMoneyNumber(draft.discountValue);
  const discountAmount =
    discountType === "percent"
      ? Math.round(basePrice * discountValue) / 100
      : discountType === "amount"
        ? Math.min(discountValue, basePrice)
        : 0;
  return {
    basePrice,
    discountType,
    discountValue,
    discountAmount,
    surchargeAmount,
    finalPrice: Math.max(basePrice - discountAmount + surchargeAmount, 0),
  };
}

const paramDefaults = {
  view: "all",
  status: "all",
  expiringDays: "14",
  paymentStatus: "all",
  overdueDays: "7",
  sort: "newest",
};

function readTablePrefs(key) {
  try {
    return JSON.parse(localStorage.getItem(key) || "{}");
  } catch {
    return {};
  }
}

export function MembersPage() {
  const { user } = useAuth();
  const canOperate = ["admin", "manager", "receptionist"].includes(user?.role);
  const tablePrefsKey = `pulsefit-member-table-${user?.id || user?.username || "local"}`;
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [createOpen, setCreateOpen] = useState(false);
  const [saveViewOpen, setSaveViewOpen] = useState(false);
  const [viewName, setViewName] = useState("");
  const [savedViews, setSavedViews] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem("pulsefit-member-views") || "[]");
    } catch {
      return [];
    }
  });
  const [density, setDensity] = useState(() => {
    return readTablePrefs(tablePrefsKey).density || "standard";
  });
  const [hiddenColumns, setHiddenColumns] = useState(() => {
    return readTablePrefs(tablePrefsKey).hiddenColumns || [];
  });
  const [tableOptionsOpen, setTableOptionsOpen] = useState(false);
  const [tableOptionsPosition, setTableOptionsPosition] = useState({
    top: 0,
    left: 0,
  });
  const tableOptionsRef = useRef(null);
  const [form, setForm] = useState(initialForm);
  const [identityLinkOpen, setIdentityLinkOpen] = useState(false);
  const [error, setError] = useState("");
  const [selection, setSelection] = useState([]);
  const search = params.get("q") || "";
  const q = useDebouncedValue(search);
  const status = params.get("status") || "all";
  const expiringDays = Number(params.get("expiringDays") || 14);
  const paymentStatus = params.get("paymentStatus") || "all";
  const overdueDays = Number(params.get("overdueDays") || 7);
  const view = params.get("view") || "all";
  const sort = params.get("sort") || (status === "expired" ? "expired_days_asc" : "newest");
  const packageId = params.get("packageId") || "";
  const salesEmployeeId = params.get("salesEmployeeId") || "";
  const page = Number(params.get("page") || 1);
  const pageSize = Number(params.get("pageSize") || readTablePrefs(tablePrefsKey).pageSize || 20);
  const memberId = params.get("member");
  const action = params.get("action");
  const createRequested = params.get("create") === "1";
  const contactId = params.get("contactId") || "";
  const contactDraft = useQuery({queryKey:["contact-draft",contactId],queryFn:()=>api("/api/contacts/"+contactId),enabled:Boolean(contactId)&&canOperate,retry:false});
  const [loadedContactId,setLoadedContactId] = useState("");
  useEffect(()=>{const r=contactDraft.data;if(!r||loadedContactId===String(r.id))return;setLoadedContactId(String(r.id));setCreateOpen(true);setForm({...createInitialForm(),name:r.name,phone:r.phone,email:r.email,salesEmployeeId:r.salesEmployeeId||"",source:"AM FITNESS landing",notes:r.submissions[0]?.message||"",sourceContactId:r.id,contactConversionKey:crypto.randomUUID(),sourceSubmissionId:r.submissions[0]?.id,contactVersion:r.version});},[contactDraft.data,loadedContactId]);
  const dayPassId = params.get("dayPassId") || "";
  const conversionPolicy = params.get("conversionPolicy") || "refunded";
  const [loadedDayPassId, setLoadedDayPassId] = useState("");
  const updateParams = useCallback(
    (changes, options = {}) =>
      setParams((current) => {
        const next = new URLSearchParams(current);
        Object.entries(changes).forEach(([key, value]) =>
          value === "" || value == null || (value === "all" && key !== "view")
            ? next.delete(key)
            : next.set(key, value),
        );
        return next;
      }, options),
    [setParams],
  );
  const members = useQuery({
    queryKey: [
      "members",
      q,
      status,
      expiringDays,
      paymentStatus,
      overdueDays,
      view,
      packageId,
      salesEmployeeId,
      sort,
      page,
      pageSize,
    ],
    queryFn: () =>
      api(
        `/api/members?${queryString({ q, status, expiringDays, paymentStatus, overdueDays, view, packageId, salesEmployeeId, sort, page, pageSize })}`,
      ),
  });
  const options = useQuery({
    queryKey: ["member-options"],
    queryFn: () => api("/api/members/options"),
    staleTime: 5 * 60_000,
  });
  const dayPassQuery = useQuery({
    queryKey: ["day-pass-draft", dayPassId],
    queryFn: () => api(`/api/day-passes/${dayPassId}`),
    enabled: Boolean(dayPassId) && canOperate,
    retry: false,
  });
  const planOptions = useMemo(
    () => groupedPlanOptions(options.data?.plans || []),
    [options.data?.plans],
  );
  const create = useMutation({
    mutationFn: async (payload) => {
      if (payload.sourceContactId) {
        const current = await api("/api/contacts/"+payload.sourceContactId);
        if (current.customerId && current.conversionKey === payload.contactConversionKey) return api("/api/members/"+current.customerId);
        const sourcePhone = normalizePhone(contactDraft.data?.submissions.find(s=>s.id===payload.sourceSubmissionId)?.phone||"");
        if (sourcePhone !== payload.phone) {
          if (!window.confirm("Số điện thoại khác so với đăng ký: "+sourcePhone+" → "+payload.phone+". Xác nhận sử dụng số mới?")) throw new Error("Đã hủy, chưa tạo hội viên.");
          payload.confirmedPhone = payload.phone;
        }
        const matches = await api("/api/contacts/member-candidates?phone="+encodeURIComponent(payload.phone));
        if (matches.items.length) {
          const choice = window.prompt("Số điện thoại đã có hội viên:\n"+matches.items.map(m=>m.id+": "+m.name+" ("+m.code+")").join("\n")+"\nNhập ID để liên kết hồ sơ cũ, hoặc nhập MỚI để tạo riêng:");
          if (choice?.trim().toUpperCase() !== "MỚI") {
            const match = matches.items.find(m=>String(m.id)===choice?.trim());
            if (!match) throw new Error("Đã hủy, chưa tạo hội viên.");
            await api("/api/contacts/"+payload.sourceContactId+"/link-member",{method:"POST",body:{version:payload.contactVersion,customerId:match.id,phone:payload.phone}});
            return api("/api/members/"+match.id);
          }
          const reason = window.prompt("Lý do tạo hồ sơ riêng cùng số điện thoại:");
          if (!reason?.trim()) throw new Error("Cần nhập lý do tạo riêng.");
          payload.confirmedDuplicatePhone = payload.phone;
          payload.duplicatePhoneReason = reason.trim();
        }
      }
      return api("/api/members", { method: "POST", body: payload });
    },
    onSuccess: (member) => {
      client.invalidateQueries({ queryKey: ["members"] });
      client.invalidateQueries({ queryKey: ["training"] });
      client.invalidateQueries({ queryKey: ["dashboard"] });
      setCreateOpen(false);
      setForm(createInitialForm());
      updateParams({ member: member.id, contactId: "", create: "" });
      client.invalidateQueries({ queryKey: ["contacts"] });
      client.invalidateQueries({ queryKey: ["alerts"] });
      notify.success({
        title: `Đã tạo hội viên ${member.name}.`,
        action: {
          label: "Xem hồ sơ",
          onClick: () => updateParams({ member: member.id }),
        },
      });
    },
    onError: (reason) => setError(reason.message),
  });
  const reactivate = useMutation({
    mutationFn: (memberId) =>
      api(`/api/members/${memberId}/reactivate`, { method: "POST" }),
    onSuccess: (member) => {
      client.invalidateQueries({ queryKey: ["members"] });
      client.invalidateQueries({ queryKey: ["member", String(member.id)] });
      client.invalidateQueries({ queryKey: ["dashboard"] });
      notify.success({
        title: `Đã kích hoạt lại hồ sơ ${member.name}.`,
        message: "Gói cũ đã hủy không được phục hồi; hãy đăng ký gói mới cho hội viên.",
        action: {
          label: "Đăng ký gói",
          onClick: () => updateParams({ view: "all", member: member.id, action: "renew" }),
        },
      });
    },
    onError: (reason) =>
      notify.errorFrom(reason, "Không thể kích hoạt lại hội viên này."),
  });
  useEffect(() => {
    if (!createRequested || !canOperate) return;
    setCreateOpen(true);
    updateParams({ create: "" }, { replace: true });
  }, [canOperate, createRequested, updateParams]);
  useEffect(() => {
    const row = dayPassQuery.data;
    if (!row || loadedDayPassId === String(row.id)) return;
    setCreateOpen(true);
    setLoadedDayPassId(String(row.id));
    setForm((current) => ({
      ...current,
      name: row.guestName || "",
      phone: row.guestPhone || "",
      gender: row.guestGender || "",
      salesEmployeeId: row.salesEmployee?.id || current.salesEmployeeId,
      notes: row.guestNote ? `Chuyển đổi từ khách tập ngày #${row.id}: ${row.guestNote}` : `Chuyển đổi từ khách tập ngày #${row.id}`,
      source: "Khách tập ngày",
      sourceDayPassId: row.id,
      sourceDayPassConversionPolicy: conversionPolicy,
      sourceDayPassAmount: row.chargedAmount || 0,
      registerMembership: true,
    }));
  }, [conversionPolicy, dayPassQuery.data, loadedDayPassId]);
  useEffect(() => {
    const focus = (event) => {
      if (
        event.key === "/" &&
        !["INPUT", "TEXTAREA", "SELECT"].includes(
          document.activeElement?.tagName,
        )
      ) {
        event.preventDefault();
        document.querySelector(".members-search input")?.focus();
      }
    };
    document.addEventListener("keydown", focus);
    return () => document.removeEventListener("keydown", focus);
  }, []);
  useEffect(() => {
    localStorage.setItem(
      tablePrefsKey,
      JSON.stringify({ density, hiddenColumns, pageSize }),
    );
  }, [density, hiddenColumns, pageSize, tablePrefsKey]);
  useEffect(() => {
    if (!tableOptionsOpen) return undefined;
    const close = (event) => {
      if (!tableOptionsRef.current?.contains(event.target)) {
        setTableOptionsOpen(false);
      }
    };
    const reposition = () => setTableOptionsOpen(false);
    document.addEventListener("pointerdown", close);
    window.addEventListener("resize", reposition);
    window.addEventListener("scroll", reposition, true);
    return () => {
      document.removeEventListener("pointerdown", close);
      window.removeEventListener("resize", reposition);
      window.removeEventListener("scroll", reposition, true);
    };
  }, [tableOptionsOpen]);
  const openMember = useCallback(
    (row, nextAction) =>
      updateParams({ member: row.id, action: nextAction || "" }),
    [updateParams],
  );
  const applySystemView = useCallback(
    (nextView) => {
      updateParams({
        view: nextView,
        q: "",
        status: "",
        expiringDays: "",
        paymentStatus: "",
        overdueDays: "",
        packageId: "",
        salesEmployeeId: "",
        page: "",
      });
      setSelection([]);
    },
    [updateParams],
  );
  const clearMemberAction = useCallback(
    () => updateParams({ action: "" }, { replace: true }),
    [updateParams],
  );
  const columns = useMemo(
    () => [
      {
        key: "member",
        label: "Hội viên",
        sortValue: (row) => row.name,
        render: (row) => (
          <button
            className="member-cell text-left"
            onClick={(event) => {
              event.stopPropagation();
              openMember(row);
            }}
          >
            <div className="avatar avatar-md">
              {row.avatarImageData ? (
                <img src={row.avatarImageData} alt="" />
              ) : (
                initials(row.name)
              )}
            </div>
            <div>
              <div className="cell-primary hover:text-blue-700">{row.name}</div>
              <div className="cell-secondary">{row.code}</div>
            </div>
          </button>
        ),
      },
      {
        key: "phone",
        label: "Điện thoại",
        className: "whitespace-nowrap max-[640px]:hidden",
        sortValue: (row) => row.phone,
        render: (row) => formatPhone(row.phone) || "—",
      },
      {
        key: "sale",
        label: "Sale",
        className: "max-[768px]:hidden",
        sortValue: (row) => row.salesEmployee?.name || "",
        render: (row) =>
          row.salesEmployee ? (
            <div>
              <span className="cell-primary">{row.salesEmployee.name}</span>
              <div className="cell-secondary">
                {row.salesEmployee.code || "Phụ trách"}
              </div>
            </div>
          ) : (
            <button
              className="text-xs font-medium text-blue-700"
              onClick={(event) => {
                event.stopPropagation();
                openMember(row, "edit");
              }}
            >
              + Gán Sale
            </button>
          ),
      },
      {
        key: "membership",
        label: "Gói & hết hạn",
        sortValue: (row) => row.membership?.status === "suspended"
          ? row.membership?.expiresAt || ""
          : row.membership?.timeline?.effectiveExpiresAt || row.membership?.expiresAt || "",
        render: (row) =>
          row.membership ? (
            <div>
              <span className="cell-primary">
                {row.membership.package.name}
              </span>
              <div className="cell-secondary">
                {row.membership.status === "suspended"
                  ? "Đang tạm dừng"
                  : shortDate(row.membership.timeline?.effectiveExpiresAt || row.membership.expiresAt)}
              </div>
            </div>
          ) : (
            <span className="text-slate-400">Chưa có gói</span>
          ),
      },
      {
        key: "debt",
        label: "Công nợ",
        className: "text-right",
        sortValue: (row) =>
          Number(row.membership?.debtAmount || 0) + Number(row.ptDebtAmount || 0),
        render: (row) => {
          const debtLines = memberDebtLines(row);
          if (!debtLines.length) {
            return canOperate ? "—" : <span className="text-slate-400">—</span>;
          }
          return (
            <div className="flex flex-col items-end gap-1">
              {debtLines.map((line) => (
                <button
                  key={line.key}
                  className="text-right text-xs font-medium text-red-700 hover:underline"
                  onClick={(event) => {
                    event.stopPropagation();
                    openMember(row, line.action);
                  }}
                >
                  {line.label}: {money(line.amount)}
                  {line.dueDate && (
                    <span className="cell-secondary block max-[640px]:hidden">
                      Hạn {shortDate(line.dueDate)}
                    </span>
                  )}
                </button>
              ))}
            </div>
          );
        },
      },
      {
        key: "debtDueDate",
        label: "Hạn thanh toán",
        className: "max-[640px]:hidden",
        sortValue: (row) =>
          memberDebtLines(row)
            .map((line) => line.dueDate || "9999-12-31")
            .sort()[0] || "",
        render: (row) => {
          const debtLines = memberDebtLines(row);
          if (!debtLines.length) return "—";
          return (
            <div className="flex flex-col items-start gap-1">
              {debtLines.map((line) => {
                const due = dueDateState(line.dueDate);
                return (
                  <button
                    key={line.key}
                    className="text-left text-xs hover:underline"
                    onClick={(event) => {
                      event.stopPropagation();
                      openMember(row, line.key === "membership" ? "deadline" : "training");
                    }}
                  >
                    <span
                      className={
                        due.overdue || due.missing
                          ? "font-medium text-red-700"
                          : "font-medium text-slate-900"
                      }
                    >
                      {line.label}: {due.text}
                    </span>
                    {!due.missing && (
                      <span
                        className={`cell-secondary block ${
                          due.overdue ? "!text-red-600" : ""
                        }`}
                      >
                        {due.detail}
                        {line.key === "membership" ? " · Đổi hạn" : ""}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          );
        },
      },
      {
        key: "trainer",
        label: "PT",
        className: "max-[640px]:hidden",
        sortValue: (row) => row.ptGroup || "",
        render: (row) =>
          row.ptGroup ? (
            <div>
              <span className="rounded bg-blue-50 px-2 py-1 text-[11px] font-semibold text-blue-700 ring-1 ring-blue-100">
                Nhóm PT {row.ptGroup}
              </span>
              <div className="cell-secondary mt-1">
                {row.activeTraining?.remainingSessions ?? 0}/{row.activeTraining?.totalSessions ?? 0} buổi
              </div>
            </div>
          ) : (
            <button
              className="text-xs font-medium text-blue-700"
              onClick={(event) => {
                event.stopPropagation();
                openMember(row, "training");
              }}
            >
              + Gán nhóm PT
            </button>
          ),
      },
      {
        key: "status",
        label: "Trạng thái",
        className: "max-[640px]:hidden",
        sortValue: (row) => row.membership?.status || row.status,
        render: (row) => (
          <StatusBadge status={row.membership?.status || row.status} />
        ),
      },
      {
        key: "actions",
        label: "Thao tác nhanh",
        className: "member-quick-cell",
        sortable: false,
        render: (row) => canOperate ? (
          row.status === "cancelled" ? (
            <div className="member-row-actions">
              <button
                className="row-action-primary"
                title="Kích hoạt lại hồ sơ"
                aria-label={`Kích hoạt lại hồ sơ ${row.name}`}
                disabled={reactivate.isPending && reactivate.variables === row.id}
                onClick={(event) => {
                  event.stopPropagation();
                  reactivate.mutate(row.id);
                }}
              >
                <RotateCcw size={15} />
                <span>Kích hoạt lại</span>
              </button>
            </div>
          ) : (
          <div className="member-row-actions">
            <button
              className="row-action-primary"
              title={row.membership ? "Gia hạn gói" : "Đăng ký gói"}
              aria-label={`${row.membership ? "Gia hạn" : "Đăng ký"} gói cho ${row.name}`}
              onClick={(event) => {
                event.stopPropagation();
                openMember(row, "renew");
              }}
            >
              <CalendarPlus size={15} />
              <span>{row.membership ? "Gia hạn" : "Đăng ký"}</span>
            </button>
            <button
              className="row-action-secondary"
              title="Thu tiền"
              aria-label={`Thu tiền ${row.name}`}
              onClick={(event) => {
                event.stopPropagation();
                openMember(row, "payment");
              }}
            >
              <CreditCard size={15} />
              <span>Thu tiền</span>
            </button>
          </div>
          )
        ) : (
          <span className="text-xs text-slate-400">Chỉ xem</span>
        ),
      },
    ],
    [canOperate, openMember, reactivate],
  );
  const activeFilters = [
    status !== "all" && [
      "Trạng thái",
      status === "expiring"
        ? `${statusFilters[status]} trong ${expiringDays} ngày`
        : statusFilters[status],
      "status",
    ],
    paymentStatus === "overdue" && [
      "Thanh toán",
      `Đến hạn/quá hạn trong ${overdueDays} ngày`,
      "paymentStatus",
    ],
    paymentStatus === "debt" && [
      "Thanh toán",
      paymentStatusFilters[paymentStatus],
      "paymentStatus",
    ],
    packageId && [
      "Gói",
      options.data?.plans.find((row) => String(row.id) === packageId)?.name,
      "packageId",
    ],
    salesEmployeeId && [
      "Sale",
      options.data?.salesEmployees.find((row) => String(row.id) === salesEmployeeId)?.name,
      "salesEmployeeId",
    ],
  ].filter(Boolean);
  const displayColumns = columns.filter(
    (column) => !hiddenColumns.includes(column.key),
  );
  const exportSelected = () => {
    const rows =
      members.data?.items.filter((row) => selection.includes(row.id)) || [];
    const csv = [
      "Mã hội viên,Họ tên,Điện thoại,Sale,Gói tập,Công nợ,Hạn thanh toán,PT,Trạng thái",
      ...rows.map((row) =>
        [
          row.code,
          row.name,
          row.phone || "",
          row.salesEmployee?.name || "",
          row.membership?.package.name || "",
          memberDebtLines(row).map((line) => `${line.label}: ${line.amount}`).join("; ") || 0,
          memberDebtLines(row).map((line) => `${line.label}: ${line.dueDate || ""}`).join("; "),
          row.ptGroup || "",
          row.status,
        ]
          .map((value) => `"${String(value).replaceAll('"', '""')}"`)
          .join(","),
      ),
    ].join("\n");
    const url = URL.createObjectURL(
      new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "pulsefit-members.csv";
    link.click();
    URL.revokeObjectURL(url);
    notify.success(`Đã xuất danh sách ${rows.length} hội viên.`);
  };
  const closeCreate = () => {
    setCreateOpen(false);
    setForm(createInitialForm());
    setError("");
    setLoadedContactId("");
    updateParams({ dayPassId: "", conversionPolicy: "", contactId: "" }, { replace: true });
  };
  const updateMembershipDraft = (changes) =>
    setForm((current) => ({
      ...current,
      membership: { ...current.membership, ...changes },
    }));
  const selectMembershipPlan = (planId) => {
    const plan = options.data?.plans.find((row) => String(row.id) === String(planId));
    const startsAt = form.membership.startsAt || format(new Date(), "yyyy-MM-dd");
    const effectiveStart =
      form.membership.activateNow === false
        ? form.membership.activationDate || startsAt
        : startsAt;
    updateMembershipDraft({
      planId,
      basePrice: plan?.price || 0,
      discountType: "none",
      discountValue: 0,
      discountAmount: 0,
      surchargeAmount: 0,
      finalPrice: plan?.price || 0,
      expiresAt: plan?.durationDays
        ? format(addDays(new Date(`${effectiveStart}T00:00:00`), plan.durationDays), "yyyy-MM-dd")
        : "",
    });
  };
  const membershipPricing = membershipPricingFor(form.membership);
  const sourceDayPassCredit =
    form.sourceDayPassId && form.sourceDayPassConversionPolicy === "deducted"
      ? Number(form.sourceDayPassAmount || 0)
      : 0;
  const membershipDebtAfterCredit = Math.max(
    membershipPricing.finalPrice -
      Number(form.membership.paidAmount || 0) -
      sourceDayPassCredit,
    0,
  );
  const savedViewMatches = useCallback(
    (saved) =>
      Object.entries(saved.filters).every(
        ([key, value]) => (params.get(key) || paramDefaults[key] || "") === value,
      ),
    [params],
  );
  const activeSavedViewId = savedViews.find(savedViewMatches)?.id;
  const deleteSavedView = (saved) => {
    const next = savedViews.filter((item) => item.id !== saved.id);
    setSavedViews(next);
    localStorage.setItem("pulsefit-member-views", JSON.stringify(next));
    notify.success(`Đã xóa chế độ xem “${saved.name}”.`);
  };
  const saveView = (event) => {
    event.preventDefault();
    const name = viewName.trim();
    if (!name) return;
    const next = [
      ...savedViews,
      {
        id: Date.now(),
        name,
        filters: {
          view,
          status,
          expiringDays: String(expiringDays),
          paymentStatus,
          overdueDays: String(overdueDays),
          packageId,
          salesEmployeeId,
          sort,
          pageSize: String(pageSize),
        },
        hiddenColumns,
        density,
      },
    ];
    setSavedViews(next);
    localStorage.setItem("pulsefit-member-views", JSON.stringify(next));
    setViewName("");
    setSaveViewOpen(false);
    notify.success(`Đã lưu chế độ xem “${viewName.trim()}”.`);
  };
  return (
    <>
      <div className="members-page">
        <PageHeader
          eyebrow="Quản lý"
          title="Hội viên"
          description="Không gian vận hành hội viên — xem và xử lý mà không rời danh sách."
          action={canOperate ? (
            <Button onClick={() => setCreateOpen(true)}>
              <Plus size={16} />
              Thêm hội viên
            </Button>
          ) : null}
        />
        <div className="workspace-views">
          {views.map(([key, label]) => (
            <button
              key={key}
              className={`workspace-view ${!activeSavedViewId && view === key ? "active" : ""}`}
              onClick={() => applySystemView(key)}
            >
              {label}
            </button>
          ))}
          {savedViews.map((saved) => {
            const active = saved.id === activeSavedViewId;
            return (
              <span
                key={saved.id}
                className={`saved-workspace-view ${active ? "active" : ""}`}
              >
                <button
                  className="saved-workspace-open"
                  onClick={() => {
                    updateParams({
                      status: "",
                      expiringDays: "",
                      paymentStatus: "",
                      overdueDays: "",
                      packageId: "",
                      salesEmployeeId: "",
                      ...saved.filters,
                      page: "",
                    });
                    setHiddenColumns(saved.hiddenColumns || []);
                    setDensity(saved.density || "standard");
                  }}
                >
                  {saved.name}
                </button>
                <button
                  className="saved-workspace-delete"
                  aria-label={`Xóa chế độ xem ${saved.name}`}
                  onClick={(event) => {
                    event.stopPropagation();
                    deleteSavedView(saved);
                  }}
                >
                  <X size={12} />
                </button>
              </span>
            );
          })}
          <button
            className="workspace-view ml-auto inline-flex items-center gap-1"
            onClick={() => setSaveViewOpen(true)}
          >
            <BookmarkPlus size={13} />
            Lưu chế độ xem
          </button>
        </div>
        {canOperate && selection.length ? (
          <div className="bulk-bar">
            <strong>{selection.length} hội viên đã chọn</strong>
            <Button size="sm" variant="secondary" onClick={exportSelected}>
              Xuất danh sách
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSelection([])}>
              Bỏ chọn
            </Button>
          </div>
        ) : (
          <div className="toolbar">
            <div className="members-search">
              <SearchInput
                value={search}
                onChange={(value) =>
                  updateParams({ q: value, page: "" }, { replace: true })
                }
                placeholder="Tên, điện thoại, mã hội viên…  /"
              />
            </div>
            <Select
              className="input w-48"
              value={status}
              onChange={(e) => {
                const nextStatus = e.target.value;
                updateParams({
                  status: nextStatus,
                  expiringDays: nextStatus === "expiring" ? expiringDays : "",
                  sort:
                    nextStatus === "expired"
                      ? "expired_days_asc"
                      : sort.startsWith("expired_days_")
                        ? ""
                        : sort,
                  page: "",
                });
              }}
            >
              <option value="all">Tất cả</option>
              <option value="active">Đang hoạt động</option>
              <option value="pending">Chờ kích hoạt</option>
              <option value="expired">Hết hạn</option>
              <option value="expiring">Sắp hết hạn trong X ngày</option>
              <option value="frozen">Bảo lưu</option>
              <option value="inactive">Tạm ngừng</option>
              <option value="cancelled">Đã hủy</option>
            </Select>
            {status === "expiring" && (
              <label className="expiry-days-field">
                <span>Trong</span>
                <Input
                  type="number"
                  min="1"
                  max="365"
                  value={expiringDays}
                  onChange={(event) =>
                    updateParams(
                      {
                        expiringDays: Math.min(
                          Math.max(Number(event.target.value) || 1, 1),
                          365,
                        ),
                        page: "",
                      },
                      { replace: true },
                    )
                  }
                />
                <span>ngày</span>
              </label>
            )}
            <Select
              className="input w-52"
              value={paymentStatus}
              onChange={(event) =>
                updateParams({
                  paymentStatus: event.target.value,
                  overdueDays:
                    event.target.value === "overdue" ? overdueDays : "",
                  page: "",
                })
              }
            >
              <option value="all">Mọi hạn thanh toán</option>
              <option value="debt">Có công nợ</option>
              <option value="overdue">Đến hạn/quá hạn trong X ngày</option>
            </Select>
            {paymentStatus === "overdue" && (
              <label className="expiry-days-field">
                <span>Trong</span>
                <Input
                  type="number"
                  min="1"
                  max="365"
                  value={overdueDays}
                  onChange={(event) =>
                    updateParams(
                      {
                        overdueDays: Math.min(
                          Math.max(Number(event.target.value) || 1, 1),
                          365,
                        ),
                        page: "",
                      },
                      { replace: true },
                    )
                  }
                />
                <span>ngày</span>
              </label>
            )}
            <Select
              className="input w-44"
              value={packageId}
              onChange={(e) =>
                updateParams({ packageId: e.target.value, page: "" })
              }
            >
              <option value="">Mọi gói tập</option>
              {options.data?.plans.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.name}
                </option>
              ))}
            </Select>
            <Select
              className="input w-40"
              value={salesEmployeeId}
              onChange={(e) =>
                updateParams({ salesEmployeeId: e.target.value, page: "" })
              }
            >
              <option value="">Mọi sale</option>
              {options.data?.salesEmployees
                .map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.name}
                  </option>
                ))}
            </Select>
            <Select
              className="input w-36"
              value={sort}
              onChange={(e) => updateParams({ sort: e.target.value, page: "" })}
            >
              <option value="newest">Mới nhất</option>
              <option value="name">Tên A–Z</option>
              <option value="status">Trạng thái</option>
              <option value="expired_days_asc">Hết hạn ít ngày nhất</option>
              <option value="expired_days_desc">Hết hạn lâu nhất</option>
              <option value="debt_due_asc">Hạn công nợ gần nhất</option>
              <option value="debt_due_desc">Hạn công nợ xa nhất</option>
            </Select>
            <div className="table-options" ref={tableOptionsRef}>
              <button
                type="button"
                className="table-options-trigger"
                aria-expanded={tableOptionsOpen}
                onClick={(event) => {
                  const rect = event.currentTarget.getBoundingClientRect();
                  const width = 224;
                  setTableOptionsPosition({
                    top: rect.bottom + 4,
                    left: Math.max(
                      8,
                      Math.min(rect.left, window.innerWidth - width - 8),
                    ),
                  });
                  setTableOptionsOpen((open) => !open);
                }}
              >
                <SlidersHorizontal size={14} />
                Hiển thị
              </button>
              {tableOptionsOpen && <div
                className="table-options-panel"
                style={tableOptionsPosition}
              >
                <strong>Mật độ bảng</strong>
                <label>
                  <input
                    type="radio"
                    name="density"
                    checked={density === "standard"}
                    onChange={() => {
                      setDensity("standard");
                    }}
                  />
                  Tiêu chuẩn
                </label>
                <label>
                  <input
                    type="radio"
                    name="density"
                    checked={density === "compact"}
                    onChange={() => {
                      setDensity("compact");
                    }}
                  />
                  Thu gọn
                </label>
                <hr />
                <strong>Cột hiển thị</strong>
                {[
                  ["phone", "Điện thoại"],
                  ["sale", "Sale"],
                  ["membership", "Gói & hết hạn"],
                  ["debt", "Công nợ"],
                  ["debtDueDate", "Hạn thanh toán"],
                  ["trainer", "PT"],
                  ["status", "Trạng thái"],
                ].map(([key, label]) => (
                  <label key={key}>
                    <input
                      type="checkbox"
                      checked={!hiddenColumns.includes(key)}
                      onChange={() =>
                        setHiddenColumns((current) =>
                          current.includes(key)
                            ? current.filter((item) => item !== key)
                            : [...current, key],
                        )
                      }
                    />
                    {label}
                  </label>
                ))}
              </div>}
            </div>
            <div className="toolbar-spacer" />
            <span className="text-xs text-slate-400">
              {members.data?.pagination.total || 0} hội viên
            </span>
          </div>
        )}
        {!!activeFilters.length && (
          <div className="active-filter-bar">
            {activeFilters.map(([label, value, key]) => (
              <button
                key={key}
                className="filter-chip"
                onClick={() =>
                  updateParams({
                    [key]: "",
                    ...(key === "status" ? { expiringDays: "" } : {}),
                    ...(key === "paymentStatus" ? { overdueDays: "" } : {}),
                    page: "",
                  })
                }
              >
                {label}: {value} ×
              </button>
            ))}
            <button
              className="text-xs text-slate-500 hover:text-slate-900"
              onClick={() =>
                updateParams({
                  status: "",
                  expiringDays: "",
                  paymentStatus: "",
                  overdueDays: "",
                  packageId: "",
                  salesEmployeeId: "",
                  page: "",
                })
              }
            >
              Xóa bộ lọc
            </button>
          </div>
        )}
        <DataTable
          columns={displayColumns}
          rows={members.data?.items}
          loading={members.isLoading}
          error={members.error}
          onRetry={members.refetch}
          selection={canOperate ? selection : undefined}
          onSelectionChange={canOperate ? setSelection : undefined}
          onRowClick={openMember}
          selectedRowId={Number(memberId)}
          density={density}
          emptyTitle={
            search || activeFilters.length || view !== "all"
              ? "Không có hội viên phù hợp"
              : "Chưa có hội viên"
          }
          emptyDescription={
            search || activeFilters.length || view !== "all"
              ? "Xóa bớt bộ lọc hoặc thử từ khóa khác."
              : "Thêm hội viên đầu tiên để bắt đầu vận hành."
          }
          emptyAction={
            search || activeFilters.length || view !== "all" ? (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  applySystemView("all");
                  updateParams({ q: "", sort: "" });
                }}
              >
                Xóa tìm kiếm và bộ lọc
              </Button>
            ) : canOperate ? (
              <Button size="sm" onClick={() => setCreateOpen(true)}>
                <Plus size={14} /> Thêm hội viên
              </Button>
            ) : null
          }
        />
        <Pagination
          data={members.data?.pagination}
          onPage={(value) => updateParams({ page: value })}
          pageSize={pageSize}
          onPageSize={(value) => updateParams({ pageSize: value, page: "" })}
        />
      </div>
      <MemberQuickDrawer
        memberId={memberId}
        onClose={() => updateParams({ member: "", action: "" })}
        initialAction={action}
        onActionConsumed={clearMemberAction}
      />
      <Modal
        open={saveViewOpen}
        onClose={() => setSaveViewOpen(false)}
        title="Lưu chế độ xem"
        description="Lưu bộ lọc và thứ tự hiện tại cho lần làm việc sau."
      >
        <form onSubmit={saveView}>
          <div className="modal-body">
            <Field label="Tên chế độ xem" required>
              <Input
                autoFocus
                value={viewName}
                onChange={(event) => setViewName(event.target.value)}
                placeholder="Ví dụ: Khách cần gọi hôm nay"
              />
            </Field>
          </div>
          <div className="form-actions">
            <Button
              data-modal-close
              variant="secondary"
              onClick={() => setSaveViewOpen(false)}
            >
              Hủy
            </Button>
            <Button type="submit" disabled={!viewName.trim()}>
              Lưu
            </Button>
          </div>
        </form>
      </Modal>
      <Modal
        open={createOpen}
        onClose={closeCreate}
        dirty={JSON.stringify(form) !== JSON.stringify(initialForm)}
        title="Thêm hội viên"
        description="Tạo hồ sơ và có thể đăng ký lịch PT ngay trong một lần lưu."
      >
        <form
          onSubmit={(event) => {
            event.preventDefault();
            setError("");
            if (contactId && !form.sourceContactId) { setError("Đang tải liên hệ. Vui lòng thử lại sau."); return; }
            if (!form.name.trim()) {
              setError("Họ tên không được để trống.");
              return;
            }
            if (normalizePhone(form.phone).length !== 10) {
              setError("Số điện thoại cần đủ 10 chữ số.");
              return;
            }
            if (form.registerMembership) {
              const debt = membershipDebtAfterCredit;
              if (!form.membership.planId) {
                setError("Vui lòng chọn gói tập.");
                return;
              }
              if (Number(form.membership.paidAmount || 0) > membershipPricing.finalPrice) {
                setError("Số tiền đã thanh toán không thể lớn hơn tổng tiền của gói.");
                return;
              }
              if (debt > 0 && !form.membership.debtDueDate) {
                setError("Vui lòng chọn hạn thanh toán cho phần công nợ.");
                return;
              }
              if (
                Number(form.membership.paidAmount || 0) > 0 &&
                form.membership.paymentMethod === "bank_transfer" &&
                !form.membership.bankAccountId
              ) {
                setError("Vui lòng chọn tài khoản nhận tiền khi thanh toán chuyển khoản.");
                return;
              }
            }
            const {
              registerMembership,
              membership,
              dahIdentityName,
              dahIdentityImageData,
              dahIdentityTime,
              status,
              ...memberForm
            } = form;
            create.mutate({
              ...memberForm,
              name: form.name.trim(),
              phone: normalizePhone(form.phone),
              email: form.email.trim(),
              membership: registerMembership
                ? {
                    ...membership,
                    basePrice: membershipPricing.basePrice,
                    discountType: membershipPricing.discountType,
                    discountValue: membershipPricing.discountValue,
                    discountAmount: membershipPricing.discountAmount,
                    surchargeAmount: membershipPricing.surchargeAmount,
                    finalPrice: membershipPricing.finalPrice,
                  }
                : undefined,
            });
          }}
        >
          <div className="modal-body space-y-5">
            {form.sourceDayPassId && (
              <section className="rounded-lg border border-sky-200 bg-sky-50 px-4 py-3 text-xs leading-5 text-sky-800">
                <strong className="block text-sm text-sky-950">Chuyển đổi từ khách tập ngày #{form.sourceDayPassId}</strong>
                Chính sách xử lý tiền tập ngày: {dayPassConversionPolicyLabels[form.sourceDayPassConversionPolicy] || "Hoàn tiền"} {money(form.sourceDayPassAmount)}.
                {form.sourceDayPassConversionPolicy === "deducted" && " Thanh toán lần này là phần thu thêm sau khi trừ khoản này."}
              </section>
            )}
            <section className="form-section">
              <h3 className="form-section-title">Thông tin cá nhân</h3>
              <div className="form-grid">
                <Field label="Họ tên" required>
                  <Input
                    autoFocus
                    autoComplete="name"
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                  />
                </Field>
                <Field label="Điện thoại" required>
                  <PhoneInput
                    required
                    value={form.phone}
                    onChange={(phone) => setForm({ ...form, phone })}
                  />
                </Field>
                <Field label="Email">
                  <Input
                    type="email"
                    autoComplete="email"
                    value={form.email}
                    onChange={(e) =>
                      setForm({ ...form, email: e.target.value })
                    }
                  />
                </Field>
                <Field label="Giới tính">
                  <Select
                    value={form.gender}
                    onChange={(e) =>
                      setForm({ ...form, gender: e.target.value })
                    }
                  >
                    <option value="">Chưa chọn</option>
                    <option>Nam</option>
                    <option>Nữ</option>
                    <option>Khác</option>
                  </Select>
                </Field>
                <Field label="Ngày sinh">
                  <DateOfBirthInput
                    value={form.dateOfBirth}
                    onChange={(dateOfBirth) =>
                      setForm({ ...form, dateOfBirth })
                    }
                  />
                </Field>
                <Field label="Mã thẻ MBS">
                  <Input
                    value={form.mbsCode}
                    onChange={(e) =>
                      setForm({ ...form, mbsCode: e.target.value })
                    }
                  />
                </Field>
              </div>
            </section>
            <section className="form-section">
              <h3 className="form-section-title">Định danh DAH</h3>
              <div className="identity-link-summary">
                <div className="identity-face">
                  {form.dahIdentityImageData ? (
                    <img src={form.dahIdentityImageData} alt="" />
                  ) : (
                    <ScanFace size={22} />
                  )}
                </div>
                <div>
                  <strong>
                    {form.personUuid ? "Đã chọn định danh" : "Chưa liên kết"}
                  </strong>
                  <span>
                    {form.personUuid ||
                      "Quét mặt trên DAH rồi chọn PersonUUID mới."}
                  </span>
                  {form.dahIdentityName && (
                    <small>
                      {form.dahIdentityName} · {dateTime(form.dahIdentityTime)}
                    </small>
                  )}
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setIdentityLinkOpen(true)}
                >
                  <ScanFace size={15} />
                  {form.personUuid ? "Đổi định danh" : "Liên kết định danh"}
                </Button>
              </div>
            </section>
            <section className="form-section">
              <h3 className="form-section-title">Phụ trách</h3>
              <div className="form-grid">
                <Field label="Nhân viên phụ trách">
                  <SearchableSelect
                    value={form.salesEmployeeId}
                    onChange={(salesEmployeeId) =>
                      setForm({ ...form, salesEmployeeId })
                    }
                    clearable
                    placeholder="Chưa phân công"
                    searchPlaceholder="Tên hoặc mã nhân viên…"
                    options={
                      options.data?.salesEmployees.map((row) => ({
                        value: row.id,
                        label: row.name,
                        meta: `${row.code} · ${row.title || "Nhân viên"}`,
                      })) || []
                    }
                  />
                </Field>
                <Field className="form-span" label="Ghi chú">
                  <Textarea
                    value={form.notes}
                    onChange={(e) =>
                      setForm({ ...form, notes: e.target.value })
                    }
                  />
                </Field>
              </div>
            </section>
            <section className="form-section">
              <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
                <input
                  type="checkbox"
                  className="mt-0.5 h-4 w-4 accent-navy-900"
                  checked={form.registerMembership}
                  onChange={(event) =>
                    setForm({ ...form, registerMembership: event.target.checked })
                  }
                />
                <span>
                  <strong className="block text-sm text-slate-800">
                    Đăng ký gói tập và thu tiền ngay
                  </strong>
                  <small className="mt-0.5 block text-xs text-slate-500">
                    Hồ sơ, gói tập và giao dịch thu tiền sẽ được lưu cùng lúc.
                  </small>
                </span>
              </label>
              {form.registerMembership && (
                <div className="mt-4 space-y-4">
                  <div className="form-grid">
                    <Field className="form-span" label="Gói tập" required>
                      <SearchableSelect
                        value={form.membership.planId}
                        onChange={selectMembershipPlan}
                        placeholder="Chọn gói tập"
                        searchPlaceholder="Tìm theo tên hoặc danh mục..."
                        options={planOptions}
                      />
                    </Field>
                    <Field label="Ngày bắt đầu">
                      <DateInput
                        value={form.membership.startsAt}
                        onChange={(startsAt) => {
                          const plan = options.data?.plans.find(
                            (row) => String(row.id) === String(form.membership.planId),
                          );
                          const effectiveStart =
                            form.membership.activateNow === false
                              ? form.membership.activationDate || startsAt
                              : startsAt;
                          updateMembershipDraft({
                            startsAt,
                            expiresAt:
                              plan?.durationDays && startsAt
                                ? format(addDays(new Date(`${effectiveStart}T00:00:00`), plan.durationDays), "yyyy-MM-dd")
                                : form.membership.expiresAt,
                          });
                        }}
                      />
                    </Field>
                    <Field label="Ngày hết hạn">
                      <DateInput
                        value={form.membership.expiresAt}
                        onChange={(expiresAt) => updateMembershipDraft({ expiresAt })}
                      />
                    </Field>
                    <Field className="form-span" label="Kích hoạt gói">
                      <label className="flex items-start gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                        <input
                          type="checkbox"
                          className="mt-0.5 h-4 w-4 accent-navy-900"
                          checked={form.membership.activateNow !== false}
                          onChange={(event) => {
                            const activateNow = event.target.checked;
                            const plan = options.data?.plans.find(
                              (row) => String(row.id) === String(form.membership.planId),
                            );
                            const startsAt = form.membership.startsAt || format(new Date(), "yyyy-MM-dd");
                            const activationDate = activateNow ? "" : form.membership.activationDate;
                            const effectiveStart = activateNow ? startsAt : activationDate || startsAt;
                            updateMembershipDraft({
                              activateNow,
                              activationDate,
                              expiresAt: plan?.durationDays
                                ? format(addDays(new Date(`${effectiveStart}T00:00:00`), plan.durationDays), "yyyy-MM-dd")
                                : form.membership.expiresAt,
                            });
                          }}
                        />
                        <span>
                          <strong className="block text-slate-900">Kích hoạt gói ngay</strong>
                          <small className="block text-slate-500">Bỏ chọn để gói ở trạng thái chờ kích hoạt.</small>
                        </span>
                      </label>
                    </Field>
                    {form.membership.activateNow === false && (
                      <Field label="Kích hoạt lần đầu tập" hint="Có thể để trống; check-in đầu tiên sẽ kích hoạt.">
                        <DateInput
                          value={form.membership.activationDate}
                          onChange={(activationDate) => {
                            const plan = options.data?.plans.find(
                              (row) => String(row.id) === String(form.membership.planId),
                            );
                            const startsAt = form.membership.startsAt || format(new Date(), "yyyy-MM-dd");
                            const effectiveStart = activationDate || startsAt;
                            updateMembershipDraft({
                              activationDate,
                              expiresAt: plan?.durationDays
                                ? format(addDays(new Date(`${effectiveStart}T00:00:00`), plan.durationDays), "yyyy-MM-dd")
                                : form.membership.expiresAt,
                            });
                          }}
                        />
                      </Field>
                    )}
                    <Field label="Tổng tiền">
                      <div className="flex flex-col gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2">
                        <span className="text-[11px] text-slate-500">Giá gốc gói</span>
                        <strong className="text-sm tabular-nums text-slate-950">
                          {money(membershipPricing.basePrice)}
                        </strong>
                      </div>
                    </Field>
                    <Field label="Ưu đãi">
                      <div className="grid grid-cols-[104px_minmax(0,1fr)] gap-2">
                        <Select
                          value={form.membership.discountType || "none"}
                          onChange={(event) =>
                            updateMembershipDraft({
                              discountType: event.target.value,
                              discountValue: 0,
                            })
                          }
                        >
                          <option value="none">Không</option>
                          <option value="percent">%</option>
                          <option value="amount">VND</option>
                        </Select>
                        {form.membership.discountType === "percent" ? (
                          <NumberUnitInput
                            value={form.membership.discountValue || ""}
                            onChange={(discountValue) => updateMembershipDraft({ discountValue })}
                            unit="%"
                            allowDecimal
                          />
                        ) : (
                          <MoneyInput
                            min={0}
                            max={membershipPricing.basePrice}
                            value={
                              form.membership.discountType === "amount"
                                ? form.membership.discountValue || 0
                                : 0
                            }
                            onChange={(discountValue) => updateMembershipDraft({ discountValue })}
                            disabled={(form.membership.discountType || "none") === "none"}
                          />
                        )}
                      </div>
                    </Field>
                    <Field label="Phụ thu">
                      <MoneyInput
                        min={0}
                        value={form.membership.surchargeAmount || 0}
                        onChange={(surchargeAmount) => updateMembershipDraft({ surchargeAmount })}
                      />
                    </Field>
                    <Field label="Thanh toán lần này">
                      <MoneyInput
                        value={form.membership.paidAmount}
                        max={Math.max(membershipPricing.finalPrice - sourceDayPassCredit, 0)}
                        onChange={(paidAmount) => updateMembershipDraft({ paidAmount })}
                      />
                    </Field>
                    <Field label="Ghi chú giá" className="form-span">
                      <Input
                        value={form.membership.pricingNote || ""}
                        onChange={(event) => updateMembershipDraft({ pricingNote: event.target.value })}
                        placeholder="Lý do ưu đãi hoặc phụ thu"
                      />
                    </Field>
                    <div className="flex flex-col justify-center rounded-md bg-slate-50 px-3 py-2">
                      <span className="text-[11px] text-slate-500">Ưu đãi</span>
                      <strong
                        className={
                          membershipPricing.discountAmount > 0
                            ? "mt-0.5 text-sm text-emerald-700"
                            : "mt-0.5 text-sm text-slate-700"
                        }
                      >
                        -{money(membershipPricing.discountAmount)}
                      </strong>
                    </div>
                    <div className="flex flex-col justify-center rounded-md bg-slate-50 px-3 py-2">
                      <span className="text-[11px] text-slate-500">Tổng tiền sau điều chỉnh</span>
                      <strong className="mt-0.5 text-sm text-slate-950">
                        {money(membershipPricing.finalPrice)}
                      </strong>
                    </div>
                    {sourceDayPassCredit > 0 && (
                      <div className="flex flex-col justify-center rounded-md bg-sky-50 px-3 py-2">
                        <span className="text-[11px] text-sky-600">Khấu trừ tập ngày</span>
                        <strong className="mt-0.5 text-sm text-sky-800">{money(sourceDayPassCredit)}</strong>
                      </div>
                    )}
                    {membershipDebtAfterCredit > 0 && (
                      <Field label="Hạn công nợ">
                        <DateInput
                          value={form.membership.debtDueDate}
                          onChange={(debtDueDate) => updateMembershipDraft({ debtDueDate })}
                        />
                      </Field>
                    )}
                    <Field label="Phương thức">
                      <Select
                        value={form.membership.paymentMethod}
                        onChange={(event) =>
                          updateMembershipDraft({
                            paymentMethod: event.target.value,
                            bankAccountId:
                              event.target.value === "cash"
                                ? ""
                                : form.membership.bankAccountId,
                          })
                        }
                      >
                        <option value="cash">Tiền mặt</option>
                        <option value="bank_transfer">Chuyển khoản</option>
                        <option value="card">Thẻ</option>
                      </Select>
                    </Field>
                    {form.membership.paymentMethod !== "cash" && (
                      <Field label="Tài khoản nhận" required={form.membership.paymentMethod === "bank_transfer"}>
                        <Select
                          value={form.membership.bankAccountId}
                          onChange={(event) =>
                            updateMembershipDraft({ bankAccountId: event.target.value })
                          }
                        >
                          <option value="">Chọn tài khoản</option>
                          {options.data?.bankAccounts.map((row) => (
                            <option key={row.id} value={row.id}>
                              {row.label}
                            </option>
                          ))}
                        </Select>
                      </Field>
                    )}
                  </div>
                  <div className="rounded-md border border-slate-200 bg-white px-3 py-2 text-xs">
                    <span className="text-slate-500">Công nợ sau khi tạo</span>
                    <strong className={`ml-2 ${membershipDebtAfterCredit > 0 ? "text-red-700" : "text-emerald-700"}`}>
                      {money(membershipDebtAfterCredit)}
                    </strong>
                  </div>
                </div>
              )}
            </section>
            {error && <div className="inline-error">{error}</div>}
          </div>
          <div className="form-actions">
            <Button data-modal-close variant="secondary" onClick={closeCreate}>
              Hủy
            </Button>
            <Button
              type="submit"
              loading={create.isPending}
              loadingText="Đang tạo…"
            >
              Tạo hội viên
            </Button>
          </div>
        </form>
      </Modal>
      <DahIdentityLinkModal
        open={identityLinkOpen}
        onClose={() => setIdentityLinkOpen(false)}
        onSelect={(candidate) =>
          setForm((current) => ({
            ...current,
            personUuid: candidate.personUuid,
            dahEventId: candidate.eventId,
            dahIdentityName: candidate.name || "",
            dahIdentityImageData: candidate.imageData || "",
            dahIdentityTime: candidate.eventTime || "",
          }))
        }
      />
    </>
  );
}
