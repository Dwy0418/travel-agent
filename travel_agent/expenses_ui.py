"""Local actual-spending UI; the exported travel journal stays reference-only."""
from datetime import date
import uuid

from . import expenses


def render(result):
    import streamlit as st
    if not result.get('release_checked') or result.get('example') or result.get('draft'):return
    st.markdown('#### 我的实际消费')
    st.caption('仅此版本的本机私人记录。你填写的是实际人民币支出，不会改写参考预算、行程或公开手册；不读取账户、不支付。无需填写卡号、付款凭据或订单号。')
    try:q=expenses.read(result)
    except expenses.ExpenseError as e:st.caption(str(e));return
    key='actual-expense-'+expenses._key(result)[:24]
    st.caption(f"版本 {q['edition']} · 未自动合并其他修订版的支出")
    a,b=st.columns(2);a.metric('已记录实付',f"¥{q['recorded_total']:,.2f}");b.metric('规划参考总额',f"¥{q['reference_total']:,.2f}")
    if q['budget_cap']:
        remaining=q['unrecorded_cap'];st.caption(f"总预算上限 ¥{q['budget_cap']:,.2f} · 上限减已记录支出 ¥{remaining:,.2f}。未记录消费不在其中，不代表实际余额。")
        if remaining<0:st.warning('已记录实际支出超过你的预算上限。原规划保持不变。')
    with st.form(key+'-form',clear_on_submit=True):
        label=st.text_input('消费用途',max_chars=60,placeholder='例如 午餐、油费',key=key+'-label')
        c1,c2=st.columns(2)
        category=c1.selectbox('消费分类',expenses.CATEGORIES,key=key+'-category')
        amount=c2.number_input('实际人民币金额',min_value=0.0,max_value=1_000_000.0,step=0.01,format='%.2f',key=key+'-amount')
        actual_day=st.date_input('消费日期',value=date.today(),min_value=date(2000,1,1),max_value=date(2100,12,31),key=key+'-date')
        submit=st.form_submit_button('记入实际消费',use_container_width=True)
    if submit:
        try:expenses.add(result,record_id=uuid.uuid4().hex,label=label,amount=str(amount),day=actual_day.isoformat(),category=category)
        except expenses.ExpenseError as e:st.warning(str(e))
        else:st.rerun()
    if not q['entries']:
        st.caption('尚未自行记录消费，不等于尚未付款。');return
    if q.get('group'):
        group=q['group'];labels=lambda n:f'同行者 {n}' if n else '请选择垫付人'
        with st.expander('同行实际消费分摊 · 本机核对',expanded=False):
            st.caption('只计算你明确分配的实际账目；参与者可少于全团。未分配金额不纳入计算，分币余数按编号从小到大补1分。不表示债务、实际转账或已结清，不写入分享。')
            st.caption(f"已分摊 {group['allocated_count']} 笔 · ¥{group['allocated_cents']/100:,.2f}；未分配 {group['unallocated_count']} 笔 · ¥{group['unallocated_cents']/100:,.2f}")
            st.table([{'同行者':labels(t['member']),'录入垫付':f"¥{t['paid_cents']/100:,.2f}",'分摊份额':f"¥{t['share_cents']/100:,.2f}",'垫付减份额':f"¥{t['net_cents']/100:+,.2f}"} for t in group['members']])
            options={row['id']:row for row in q['entries']}
            chosen=st.selectbox('选择要分摊的消费',list(options),format_func=lambda v:f"{options[v]['label']} · ¥{options[v]['amount']:.2f}",key=key+'-split-record')
            current=options[chosen].get('split') or {};roles=list(range(1,group['member_count']+1))
            # Include the currently stored split in the widget identity so a
            # refresh from the other local surface gets its exact latest value.
            field_key=key+'-split-'+chosen+'-'+str(current.get('payer',0))+'-'+','.join(map(str,current.get('participants',[])))
            with st.form(field_key):
                payer=st.selectbox('实际垫付人',[0,*roles],index=current.get('payer',0),format_func=labels,key=field_key+'-payer')
                participants=st.multiselect('这笔消费由哪些同行者均分',roles,default=current.get('participants',[]),format_func=labels,key=field_key+'-participants')
                save=st.form_submit_button('保存本笔分摊')
                clear=st.form_submit_button('清除分摊（保留消费）')
            if save or clear:
                try:
                    if save and (not payer or not participants):raise expenses.ExpenseError('请选择实际垫付者和至少一位分摊同行者；清除请使用独立按钮。')
                    expenses.split(result,chosen,payer=0 if clear else payer,participants=[] if clear else participants)
                except expenses.ExpenseError as e:st.warning(str(e))
                else:st.rerun()
    with st.expander(f"已记录 {len(q['entries'])} 笔实际消费",expanded=True):
        for row in q['entries']:
            c1,c2,c3=st.columns([4,2,2]);c1.write(row['label']);c1.caption(row['date']+' · '+row['category']);c2.write(f"¥{row['amount']:,.2f}")
            if c3.button('移除',key=key+'-remove-'+row['id']):st.session_state[key+'-pending']=row['id']
            if st.session_state.get(key+'-pending')==row['id']:
                st.warning('仅删除这笔自行录入的记录及它的分摊，不退款、不改行程。')
                yes,no=st.columns(2)
                if yes.button('确认移除',key=key+'-confirm-'+row['id']):
                    try:expenses.delete(result,row['id'],confirm=True)
                    except expenses.ExpenseError as e:st.warning(str(e))
                    else:st.session_state.pop(key+'-pending',None);st.rerun()
                if no.button('保留',key=key+'-cancel-'+row['id']):st.session_state.pop(key+'-pending',None);st.rerun()
