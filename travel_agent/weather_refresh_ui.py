"""On-demand forecast UI; no background calls or original-plan mutation."""
from . import execution,weather_refresh


def render(result,day_no):
    import streamlit as st
    if not result.get('release_checked') or result.get('example') or result.get('draft'):return
    ref=execution.fingerprint(result);key=f'weather-refresh-{ref[:16]}-{day_no}'
    if st.button(f'刷新第 {day_no} 天当地天气',key=key,use_container_width=True,help='仅点击时查询已验景点或住宿代表点的当地日期预报，不改原手册。'):
        with st.spinner('正在按实际地点、当地日期读取日预报…'):
            try:report=weather_refresh.refresh(result,day_no)
            except weather_refresh.WeatherIssue as exc:st.warning(str(exc));return
        st.session_state['_weather_refresh_report']={'ref':ref,'report':report}
    saved=st.session_state.get('_weather_refresh_report') or {};report=saved.get('report') or {}
    if saved.get('ref')!=ref or report.get('day')!=day_no:return
    with st.container(border=True):
        st.markdown(f"#### {report['date']} · 当地预报参考")
        st.caption(f"{report['source']} · 本次检查时刻 {report['queried_at_utc']} UTC；不是气象预警发布时间。")
        st.caption(report['note'])
        if not report['points']:st.info('当天没有可用的已验代表地点，不用城市中心天气替代。')
        for point in report['points']:
            st.markdown('**'+point['name']+'** · '+point['region'])
            if len(point['covered'])>1:st.caption('同片区参考：'+'、'.join(point['covered'])+'（不代表每个地点微气候）')
            st.caption(f"代表点 WGS-84 {point['lng']:.5f}, {point['lat']:.5f} · 当地时区 {point['timezone']} · 请求时刻 {point.get('query_time','未请求')} · 可请求至 {point.get('horizon_end','未知')}")
            if point['status']=='forecast':
                low,high=point['min_temp'],point['max_temp'];a,b=st.columns(2)
                temperature=(f'{low:g} 至 {high:g} °C' if low is not None and high is not None else f'最低 {low:g} °C' if low is not None else f'最高 {high:g} °C' if high is not None else '未提供')
                a.metric(point['phenomenon'] or '天气现象未提供',temperature)
                b.metric('全天降水概率最大值',f"{point['precip_probability_max']:g}%" if point['precip_probability_max'] is not None else '未提供')
                st.caption(f"来源返回日期 {point.get('returned_start','')} – {point.get('returned_end','')}")
            st.caption(point['message'])
            for suggestion in point.get('suggestions') or []:st.write('随身准备 · '+suggestion)
            if point.get('official_warning_url'):st.markdown('[中央气象台 · 查看当地官方预警（需联网）]('+point['official_warning_url']+')')
        if report['unqueried']:
            with st.expander('未查询地点及原因'):
                for row in report['unqueried']:st.write(row['name']+' · '+row['reason'])
        st.markdown('[Open-Meteo 日预报口径及来源]('+report['source_url']+')')
        st.caption('如需因天气调整，使用上方按实际时间预览，或每日行程中的正式换站；不会自动改动路线、订单或价格。')
