import {heading, panel} from '../components/common/heading.js';
import {records} from '../components/common/records.js';
import {sealStatusLabels} from '../constants/workflow.js';
import {topic} from '../constants/project.js';
import {date, esc} from '../utils/dom.js';
import {submit} from '../hooks/submit.js';

function sealBadge(status) {
  return `<span class="status" data-state="${esc(status)}">${esc(sealStatusLabels[status] || status)}</span>`;
}

export function sealsPage(state) {
  const isOperator = state.session.role === 'operator';
  const rows = state.seals.map(row => [
    esc(row.formula_id),
    esc(row.commit_seq),
    sealBadge(row.status),
    `${esc(row.cleared_copies)} / ${esc(row.total_copies)}`,
    esc(row.reason || '—'),
    esc(row.registered_by),
    esc(date(row.registered_at)),
    row.last_error ? esc(row.last_error) : '—',
  ]);
  const form = isOperator
    ? `<form id="seal-form" class="seal-form">
        <label>配方编号<input name="formula_id" required maxlength="64" placeholder="如 GL-W05"></label>
        <label>版次（提交序号）<input name="commit_seq" type="number" min="0" step="1" required placeholder="如 22"></label>
        <label class="wide">封存依据（到期说明）<input name="reason" required maxlength="500" placeholder="外购授权到期，按版次销毁正文"></label>
        <div class="actions"><button>登记封存</button></div>
      </form>`
    : '<p class="note">仅经办员可登记封存；观察员与复核员可查看进度。</p>';
  return `${heading(topic.modules[4], '到期外购釉方按版次登记封存。封存后该版只显示版次与封存状态，正文副本清完才显示已封存，清理中断可续跑。')}
    <div class="spread">
      <section aria-label="封存登记与进度">
        ${records(['配方编号', '版次', '封存状态', '已清/总副本', '封存依据', '登记人', '登记时间', '备注'], rows, '尚无封存记录。')}
        <p class="note">状态为「清理中 / 待清理」时页面自动刷新；「已封存」表示库内该版正文副本已全部清完。</p>
      </section>
      <aside class="brief">
        <h2>登记封存</h2>
        ${form}
      </aside>
    </div>
    ${panel('凭校验码查已签证据', `<p class="note">封存只红化报告正文，已签证据的校验码保持不变，仍可凭原码检索。</p>
      <form id="digest-form" class="digest-form">
        <label>结果校验码（SHA-256）<input name="digest" required maxlength="64" placeholder="粘贴 64 位十六进制校验码"></label>
        <div class="actions"><button class="secondary">查询证据</button></div>
      </form>
      <div id="digest-result" class="digest-result"></div>`)}`;
}

export function bindSeals(state, api, refresh, fail) {
  submit('seal-form', async data => {
    await api('/seals', {
      method: 'POST',
      data: {
        formula_id: data.get('formula_id'),
        commit_seq: Number(data.get('commit_seq')),
        reason: data.get('reason'),
      },
    });
    await refresh();
  }, fail);

  submit('digest-form', async data => {
    const box = document.getElementById('digest-result');
    try {
      const result = await api('/evidence/lookup', {
        method: 'POST',
        data: {digest: data.get('digest')},
      });
      box.innerHTML = `<p class="note">命中证据：执行 ${esc(result.run_id)}，复核状态 ${
        esc(result.reviewer || '待复核')}。</p><a class="button" href="#evidence/${esc(result.id)}">查看证据</a>`;
    } catch (error) {
      box.innerHTML = `<p class="error">${esc(error.message)}</p>`;
    }
  }, fail);
}
