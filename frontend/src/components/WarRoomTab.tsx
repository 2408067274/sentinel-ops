import { useEffect, useRef, useState } from 'react';
import {
  approveIncident,
  draftIncidentPostmortem,
  enqueueIncident,
  fetchAutoTriageStatus,
  fetchLiveTelemetry,
  getIncident,
  injectFault,
  listIncidents,
  resetFaults,
  streamIncidentEvents,
  toggleAutoTriage,
} from '../api/client';
import type {
  AutoTriageStatus,
  EvidenceRecord,
  IncidentDetail,
  IncidentSummaryRow,
  LiveTelemetry,
  PostmortemDraft,
  SSEEventItem,
  TelemetryPoint,
} from '../types';
import EvidenceDrawer from './EvidenceDrawer';
import ChaosControlRail from './warroom/ChaosControlRail';
import InvestigationStage from './warroom/InvestigationStage';
import PostmortemModal from './warroom/PostmortemModal';
import TelemetryBento from './warroom/TelemetryBento';
import WorkflowStepperBanner from './warroom/WorkflowStepperBanner';
import { type FlowStep, PRESET_INCIDENTS } from './warroom/constants';

/**
 * 排障作战室主容器组件：
 * 统筹靶场实时遥测轮询、自动巡检感知、工单入队与 SSE `Last-Event-ID` 事件流订阅、
 * HITL 人工审批放行，以及复盘 Runbook 沉淀飞轮弹窗。
 */
export default function WarRoomTab() {
  const [telemetry, setTelemetry] = useState<LiveTelemetry | null>(null);
  const [series, setSeries] = useState<TelemetryPoint[]>([]);
  const [history, setHistory] = useState<IncidentSummaryRow[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [detail, setDetail] = useState<IncidentDetail | null>(null);
  const [sseEvents, setSseEvents] = useState<SSEEventItem[]>([]);
  const [selectedEvidence, setSelectedEvidence] = useState<EvidenceRecord | null>(null);

  const [titleInput, setTitleInput] = useState(PRESET_INCIDENTS[0].title);
  const [descInput, setDescInput] = useState(PRESET_INCIDENTS[0].description);
  const [approver, setApprover] = useState('sre-operator');
  const [approvalComment, setApprovalComment] = useState('已核对根因与证据链，确认执行');
  const [humanChecked, setHumanChecked] = useState(false);

  const [busyMsg, setBusyMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [autoTriage, setAutoTriage] = useState<AutoTriageStatus | null>(null);
  const [autoNotice, setAutoNotice] = useState<string | null>(null);
  const [showManualForm, setShowManualForm] = useState(false);
  const [postmortemDraft, setPostmortemDraft] = useState<PostmortemDraft | null>(null);
  const [draftingPostmortem, setDraftingPostmortem] = useState(false);

  const streamAbortRef = useRef<AbortController | null>(null);
  const lastSeqRef = useRef<number>(0);
  const knownIncidentIdsRef = useRef<Set<string> | null>(null);
  const activeIdRef = useRef<string | null>(null);
  const activeStatusRef = useRef<string | null>(null);

  useEffect(() => {
    activeIdRef.current = activeId;
  }, [activeId]);

  useEffect(() => {
    activeStatusRef.current = detail?.status ?? null;
  }, [detail?.status]);

  /**
   * 订阅工单 SSE 实时事件流，并在收到关键状态跃迁事件时刷新工单详情与历史列表。
   */
  const connectStream = async (incidentId: string, fromSeq: number) => {
    streamAbortRef.current?.abort();
    const controller = new AbortController();
    streamAbortRef.current = controller;

    try {
      await streamIncidentEvents(
        incidentId,
        fromSeq,
        (ev) => {
          lastSeqRef.current = Math.max(lastSeqRef.current, ev.id);
          setSseEvents((prev) => (prev.some((p) => p.id === ev.id) ? prev : [...prev, ev]));
          if (ev.kind === 'WAITING_APPROVAL' || ev.kind === 'INCIDENT_COMPLETED' || ev.kind === 'INCIDENT_FAILED') {
            getIncident(incidentId).then(setDetail).catch(() => {});
            listIncidents().then((res) => setHistory(res.incidents)).catch(() => {});
          }
        },
        controller.signal,
      );
      getIncident(incidentId).then(setDetail).catch(() => {});
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        setErrMsg(e instanceof Error ? e.message : 'SSE 连接中断');
      }
    }
  };

  /** 切换当前选中的历史工单：重置时间线序号并重新建立 SSE 订阅。 */
  const handleSelectIncident = async (incidentId: string) => {
    setErrMsg(null);
    setSelectedEvidence(null);
    setHumanChecked(false);
    setActiveId(incidentId);
    setSseEvents([]);
    lastSeqRef.current = 0;
    try {
      const d = await getIncident(incidentId);
      setDetail(d);
    } catch {
      setDetail(null);
    }
    connectStream(incidentId, 0);
  };

  /**
   * 每 4 秒同步实时遥测、历史工单与自动巡检状态；
   * 若检测到自动巡检拉起的新工单且当前处于空闲/终态，则自动接入该工单实时流。
   */
  const refreshTelemetryAndHistory = async () => {
    try {
      const [tel, hist, watcher] = await Promise.all([
        fetchLiveTelemetry(),
        listIncidents(),
        fetchAutoTriageStatus().catch(() => null),
      ]);
      setTelemetry(tel);
      setHistory(hist.incidents);
      if (watcher) {
        setAutoTriage(watcher);
      }

      if (knownIncidentIdsRef.current === null) {
        knownIncidentIdsRef.current = new Set(hist.incidents.map((row) => row.incident_id));
      } else {
        const known = knownIncidentIdsRef.current;
        const brandNew = hist.incidents.filter((row) => !known.has(row.incident_id));
        for (const row of brandNew) {
          known.add(row.incident_id);
        }
        const newestAuto = brandNew.find(
          (row) => row.incident_id.startsWith('inc-auto-') || row.incident_id.startsWith('inc-am-'),
        );
        const curActive = activeIdRef.current;
        const curStatus = activeStatusRef.current || '';
        const isIdleOrTerminal = !curActive || ['COMPLETED', 'FAILED', 'REJECTED'].includes(curStatus);
        if (newestAuto && isIdleOrTerminal) {
          setAutoNotice(`自动告警巡检已捕获异常并拉起工单 ${newestAuto.incident_id}，已自动接入实时排查流`);
          handleSelectIncident(newestAuto.incident_id);
        }
      }

      const nowLabel = new Date().toLocaleTimeString('zh-CN', { hour12: false });
      const pt: TelemetryPoint = {
        ts: nowLabel,
        p99Ms: Math.round((tel.metrics.http_p99_seconds || 0) * 1000),
        errPct: Number(((tel.metrics.http_5xx_rate || 0) * 100).toFixed(2)),
        hikariActive: tel.metrics.hikari_active || 0,
        heapMb: Math.round(tel.metrics.jvm_heap_used_mb || 0),
      };
      setSeries((prev) => [...prev.slice(-19), pt]);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : '遥测拉取失败');
    }
  };

  useEffect(() => {
    refreshTelemetryAndHistory();
    const timer = window.setInterval(refreshTelemetryAndHistory, 4000);
    return () => {
      window.clearInterval(timer);
      streamAbortRef.current?.abort();
    };
  }, []);

  /** 生成唯一工单与幂等请求 ID，将告警入队 Redis Stream 并立即订阅 SSE 流。 */
  const startIncident = async (title: string, description: string) => {
    const rand = Math.random().toString(16).slice(2, 8);
    const incidentId = `inc-${Date.now().toString(36)}-${rand}`;
    const requestId = `req-${Date.now().toString(36)}-${rand}`;

    setActiveId(incidentId);
    setDetail(null);
    setSseEvents([]);
    setSelectedEvidence(null);
    setHumanChecked(false);
    lastSeqRef.current = 0;
    knownIncidentIdsRef.current?.add(incidentId);

    await enqueueIncident({
      incident_id: incidentId,
      request_id: requestId,
      title: title.trim() || '生产异常排查',
      description: description.trim() || '排查 order-service 实时异常',
      service: 'order-service',
      severity_hint: 'P1',
    });
    await listIncidents().then((res) => setHistory(res.incidents));
    connectStream(incidentId, 0);
  };

  /** 手动表单触发工单排查。 */
  const handleTriggerIncident = async () => {
    setErrMsg(null);
    setBusyMsg('正在提交告警到 Redis Stream 并拉起 6 角色 AI 排查...');
    try {
      await startIncident(titleInput, descInput);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : '入队失败');
    } finally {
      setBusyMsg(null);
    }
  };

  /** 一键演练 F02 数据库行锁全链路：先注入故障与压测流量，1.5s 后自动拉起 AI 排查。 */
  const handleQuickDemoF02 = async () => {
    setErrMsg(null);
    setBusyMsg('① 正在向靶场注入 F02 数据库行锁并产生压测流量...');
    try {
      const preset = PRESET_INCIDENTS[0];
      setTitleInput(preset.title);
      setDescInput(preset.description);
      await injectFault('F02', true);
      await refreshTelemetryAndHistory();
      setBusyMsg('② 已制造阻塞流量，1.5 秒后自动拉起 AI 多路工具排查...');
      await new Promise((resolve) => window.setTimeout(resolve, 1500));
      await startIncident(preset.title, preset.description);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : '一键演练启动失败');
    } finally {
      setBusyMsg(null);
    }
  };

  /** 注入指定混沌故障并刷新遥测。 */
  const handleChaosInject = async (faultId: string) => {
    setErrMsg(null);
    setBusyMsg(`正在注入故障 ${faultId} 并产生突发压测流量...`);
    try {
      await injectFault(faultId, true);
      await refreshTelemetryAndHistory();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : `注入 ${faultId} 失败`);
    } finally {
      setBusyMsg(null);
    }
  };

  /** 切换后台自动告警巡检开关。 */
  const handleToggleAutoTriage = async () => {
    setErrMsg(null);
    const nextEnabled = !(autoTriage?.enabled ?? true);
    try {
      const updated = await toggleAutoTriage(nextEnabled);
      setAutoTriage(updated);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : '切换自动巡检状态失败');
    }
  };

  /** 复位靶场全部混沌开关并刷新遥测。 */
  const handleChaosReset = async () => {
    setErrMsg(null);
    setBusyMsg('正在复位靶场全部故障开关...');
    try {
      await resetFaults();
      await refreshTelemetryAndHistory();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : '复位失败');
    } finally {
      setBusyMsg(null);
    }
  };

  /**
   * 提交 HITL 人工审批决定：批准时强制校验复核勾选，提交后从 `lastSeqRef` 续订 SSE 以接收自愈与 Post-Check 事件。
   */
  const handleApproval = async (approved: boolean) => {
    if (!activeId) return;
    if (approved && !humanChecked) {
      setErrMsg('请先勾选“我已人工核对根因与证据引用，确认执行受控变更”。');
      return;
    }
    setErrMsg(null);
    setBusyMsg(approved ? '正在执行白名单自愈动作并开展 Post-Check 复检...' : '正在记录拒绝决定...');
    try {
      const updated = await approveIncident(activeId, {
        approved,
        approved_by: approver.trim() || 'sre-operator',
        comment: approvalComment.trim(),
      });
      setDetail(updated);
      await refreshTelemetryAndHistory();
      connectStream(activeId, lastSeqRef.current);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : '审批提交失败');
    } finally {
      setBusyMsg(null);
    }
  };

  /** 基于当前工单诊断结果起草 Postmortem Runbook 并打开审核发布飞轮弹窗。 */
  const handleDraftPostmortem = async () => {
    if (!activeId) return;
    setErrMsg(null);
    setDraftingPostmortem(true);
    try {
      const draft = await draftIncidentPostmortem(activeId, true);
      setPostmortemDraft(draft);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : '生成复盘 Runbook 草案失败');
    } finally {
      setDraftingPostmortem(false);
    }
  };

  const evidenceById = new Map<string, EvidenceRecord>();
  for (const item of detail?.evidence_items || []) {
    evidenceById.set(item.evidence_id, item);
  }

  const activeFlags = telemetry?.runtime_config.activeFaultFlags || [];
  const failedEvent = [...sseEvents].reverse().find((ev) => ev.kind === 'INCIDENT_FAILED');
  const isFailed = detail?.status === 'FAILED' || Boolean(failedEvent);
  const step1Done = activeFlags.length > 0 || activeId !== null;
  const step2Done = Boolean(detail?.verdict) || detail?.status === 'WAITING_APPROVAL' || detail?.status === 'COMPLETED';
  const step3Done = detail?.status === 'COMPLETED' || Boolean(detail?.post_check);
  const step4Done = Boolean(detail?.status === 'COMPLETED' && detail?.post_check?.verified_healthy);

  const flowSteps: FlowStep[] = [
    {
      num: 1,
      title: '故障注入',
      desc: '向靶场制造异常流量',
      state: step1Done ? 'done' : 'active',
    },
    {
      num: 2,
      title: '多路 AI 取证',
      desc: '并行调用 6 个 MCP 工具',
      state: isFailed && !step2Done ? 'failed' : step2Done ? 'done' : activeId ? 'active' : 'pending',
    },
    {
      num: 3,
      title: '人工审批止血',
      desc: '核验证据后执行白名单动作',
      state: step3Done ? 'done' : detail?.status === 'WAITING_APPROVAL' ? 'active' : 'pending',
    },
    {
      num: 4,
      title: '恢复复检',
      desc: '验证阻塞清零与指标回落',
      state: step4Done ? 'done' : step3Done ? 'active' : 'pending',
    },
  ];

  return (
    <div className="space-y-6">
      <WorkflowStepperBanner
        flowSteps={flowSteps}
        autoTriage={autoTriage}
        busyMsg={busyMsg}
        errMsg={errMsg}
        autoNotice={autoNotice}
        onToggleAutoTriage={handleToggleAutoTriage}
        onChaosReset={handleChaosReset}
        onQuickDemoF02={handleQuickDemoF02}
        onDismissAutoNotice={() => setAutoNotice(null)}
        onDismissErr={() => setErrMsg(null)}
      />

      <TelemetryBento telemetry={telemetry} series={series} />

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <ChaosControlRail
          activeFlags={activeFlags}
          autoTriage={autoTriage}
          showManualForm={showManualForm}
          titleInput={titleInput}
          descInput={descInput}
          busyMsg={busyMsg}
          history={history}
          activeId={activeId}
          onInjectFault={handleChaosInject}
          onToggleManualForm={() => setShowManualForm((prev) => !prev)}
          onChangeTitle={setTitleInput}
          onChangeDesc={setDescInput}
          onTriggerIncident={handleTriggerIncident}
          onSelectIncident={handleSelectIncident}
        />

        <InvestigationStage
          activeId={activeId}
          detail={detail}
          sseEvents={sseEvents}
          evidenceById={evidenceById}
          isFailed={isFailed}
          failedEvent={failedEvent}
          busyMsg={busyMsg}
          approver={approver}
          approvalComment={approvalComment}
          humanChecked={humanChecked}
          onQuickDemoF02={handleQuickDemoF02}
          onChangeApprover={setApprover}
          onChangeApprovalComment={setApprovalComment}
          onChangeHumanChecked={setHumanChecked}
          onApproval={handleApproval}
          onSelectEvidence={setSelectedEvidence}
          onDraftPostmortem={handleDraftPostmortem}
          draftingPostmortem={draftingPostmortem}
        />
      </div>

      <EvidenceDrawer evidence={selectedEvidence} onClose={() => setSelectedEvidence(null)} />
      <PostmortemModal
        draft={postmortemDraft}
        onClose={() => setPostmortemDraft(null)}
        onPublished={(res) => {
          setAutoNotice(`复盘 Runbook (${res.doc_id}) 已审核写入 RAG 知识库，当前总语料 ${res.corpus_size} 篇`);
        }}
      />
    </div>
  );
}
