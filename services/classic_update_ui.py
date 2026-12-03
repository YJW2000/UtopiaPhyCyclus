"""The startup prompt and settings page share one release check per open session."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from threading import Lock

import streamlit as st

from services import classic_update as update


_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='version-check')
_inflight = {}
_lock = Lock()
_started = set()


def check(root):
    local = update.installation(root)
    return local, update.check_release(local)


def begin(root):
    with _lock:
        task = _inflight.get(root)
        if task is None or task.done():
            task = _inflight[root] = _executor.submit(check, root)
    st.session_state['_version_task'] = task
    st.session_state.pop('_version_state', None)


def finish():
    task = st.session_state.get('_version_task')
    if task is None or not task.done():
        return
    try:
        local, release = task.result()
        st.session_state['_version_state'] = (local, release, None)
    except Exception as error:
        st.session_state['_version_state'] = (None, None, str(error))
    del st.session_state['_version_task']


@st.fragment(run_every=2)
def poll_check():
    finish()
    if '_version_task' not in st.session_state:
        st.rerun()


def details(release):
    st.caption(f"发布日期 {release.published[:10]}")
    if release.notes.strip():
        with st.expander('更新说明'):
            st.text(release.notes)
    st.link_button('查看 GitHub 发行版', release.page)


def install(root, local, release, key):
    if local.kind == 'frozen':
        st.info('此 Windows 完整或精简便携版可迁移至新版桌面安装器。安装后，在设置中选择当前题库目录即可继续使用。')
        return
    if local.kind == 'manual':
        st.info('此安装方式请在发行页下载安装新版，并按发行说明迁移个人题库。')
        return
    if local.kind == 'zip' and not release.digest:
        st.warning('发行页尚未提供此平台的已校验更新包。')
        return
    if release.size:
        st.caption(f'下载大小 {release.size / (1024 ** 2):.1f} MB')
    ready = st.checkbox('我已保存草稿，可以重启题库', key=key + '_saved')
    if st.button('重启并更新', type='primary', key=key, disabled=not ready):
        try:
            from streamlit.runtime import Runtime
            runtime = Runtime.instance()
            if runtime._session_mgr.num_active_sessions() > 1:
                raise ValueError('有其他浏览器页面正在使用本题库，请先保存并关闭那些页面。')
            options = ['--server.port=' + str(st.get_option('server.port')), '--server.headless=true']
            # Direct streamlit CLI launches may include user-selected bind/config options.
            argv = sys.orig_argv
            if 'run' in argv and 'utopia_phycyclus_app.py' in ' '.join(argv):
                i = next((i for i, a in enumerate(argv) if Path(a).name == 'utopia_phycyclus_app.py'), None)
                if i is not None:
                    options = [*options, *argv[i + 1:]]
            with st.spinner('正在准备并核验更新…'):
                meter = st.empty()
                def show_size(received, total):
                    if total:
                        meter.progress(min(received / total, 1.0), text='正在下载更新')
                update.start_update(root, release, st.get_option('server.port'), options, progress=show_size)
            st.info('题库正在重启，本页会重新连接。')
            runtime.stop()
        except Exception as error:
            st.error(f'无法更新。{error}')


def startup_update_notice(root):
    root = Path(root).resolve()
    # A direct 'streamlit run' has no parent launcher to recover interrupted work.
    with _lock:
        if root not in _started:
            try:
                update.apply.recover(root)
            except (OSError, RuntimeError, ValueError) as error:
                st.warning(f'题库更新尚未结束。{error}')
                return
            _started.add(root)
    if '_version_state' not in st.session_state and '_version_task' not in st.session_state:
        begin(root)
    finish()
    if '_version_task' in st.session_state:
        poll_check()
        return
    local, release, error = st.session_state['_version_state']
    if (not error and release and update.version_key(release.version) > update.version_key(local.version)
            and st.session_state.get('_version_later') != release.tag):
        with st.container(border=True):
            st.subheader(f'发现新版本 {release.version}')
            st.write(f'当前版本 {local.version}。请先保存正在编辑的题目，再重启更新。')
            details(release)
            install(root, local, release, 'startup_install_release')
            if st.button('下次打开时提醒', key='startup_skip_release'):
                st.session_state['_version_later'] = release.tag
                st.rerun()


def render_update_settings(root):
    root = Path(root).resolve()
    st.subheader('版本更新')
    try:
        local = update.installation(root)
    except (ValueError, OSError) as error:
        st.error(str(error))
        return
    st.write(f'当前版本 {local.version}')
    result = root / '.runtime/version-update/result.json'
    if result.is_file():
        try:
            st.caption(str(update.apply.read_json(result)))
        except (ValueError, OSError):
            pass
    if st.button('检查更新', key='settings_check_release', disabled='_version_task' in st.session_state):
        begin(root)
        st.rerun()
    state = st.session_state.get('_version_state')
    if not state:
        st.caption('正在连接 GitHub 检查版本…')
        return
    _, release, error = state
    if error:
        st.warning(f'检查更新失败，可稍后重试。{error}')
    elif release is None:
        st.caption('GitHub 暂无适用于此安装方式的本学科正式发行版。')
    else:
        st.write(f'最新发行版本 {release.version}')
        details(release)
        if update.version_key(release.version) > update.version_key(local.version):
            install(root, local, release, 'settings_install_release')
        else:
            st.caption('当前已是最新版本。')
