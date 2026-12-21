// Included inside reader.js. A record is both the local value and a durable outbox entry.
// Empty values are tombstones. Revisions come from the server, never the device clock.
function readerStore() {
    const box=$('#sync'), report=page.dataset.report
    const {project,publishable}=box.dataset
    const fields=new Map()
    library.forEach((_,i)=>['note:','saved:'].forEach(prefix=>fields.set(prefix+itemKey(i),i)))
    const root=key+'v2:'+project+':', sessionKey=root+'session'
    const state=$('#sync-state'), message=$('#sync-message'), auto=$('#sync-auto')
    const password=$('#sync-password'), login=$('#sync-login'), open=$('#sync-open')
    const cache=new Map()
    let durable=true, busy=false, timer, failure='', epoch=0
    function get(name) {
        if(cache.has(name)) return cache.get(name)
        try {return localStorage.getItem(name)} catch {durable=false;return null}
    }
    function put(name,value) {
        try {
            if(value===null) localStorage.removeItem(name)
            else localStorage.setItem(name,value)
            cache.delete(name)
            return true
        } catch {
            durable=false
            cache.set(name,value)
            return false
        }
    }
    const json=name=>{try{return JSON.parse(get(name))}catch{return null}}
    let session=json(sessionKey)
    const owner=()=>session?.id || 'guest'
    const dir=(uid=owner())=>root+uid+':'
    const enabled=()=>!!session && get(dir()+'pause')!=='1'
    function record(k,uid=owner()) {
        const row=json(dir(uid)+k)
        if(row) return row
        const value=uid==='guest' ? get(key+k)||'' : ''
        return {value,rev:0,dirty:false,other:[]}
    }
    const read=k=>record(k).value
    const save=(k,row)=>put(dir()+k,JSON.stringify(row))
    function write(k,value) {
        const row=record(k)
        const ok=save(k,{...row,value,dirty:true,other:row.other.filter(v=>v!==value)})
        display()
        schedule(900)
        return ok
    }
    function redraw() {
        if(note.value!==noteFor(active)) note.value=noteFor(active)
        $('#status').textContent=durable?tr('保存在本机','Stored locally'):temporary
        refresh()
        if($('#find').open) hits()
        display()
    }
    function display() {
        let count=0
        const conflicts=$('#sync-conflicts')
        conflicts.replaceChildren()
        for(const [k,i] of fields) {
            const row=record(k)
            if(row.dirty) count++
            if(!row.other.length) continue
            const area=tag('section','')
            area.append(tag('h3','',tr('版本冲突 · ','Conflict · ')+itemLabel(i)))
            const versions=[row.value,...row.other]
            versions.forEach((v,j)=>{
                const label=j===0?tr('保留当前版本','Keep current'):tr('使用此版本','Use this version')
                area.append(tag('p','variant',v || tr('（空笔记）','(Empty note)')),button('',label,()=>resolve(v)))
            })
            const combined=versions.filter(Boolean).join('\n\n')
            if(combined.length<=100000) area.append(button('primary',tr('合并非空内容','Combine text'),()=>resolve(combined)))
            function resolve(value) {
                if(!confirm(tr('确认使用所选内容并结束冲突？','Use this text and resolve the conflict?'))) return
                save(k,{value,rev:row.rev,dirty:true,other:[]})
                redraw()
                schedule(0)
            }
            conflicts.append(area)
        }
        const n=conflicts.childElementCount
        const last=get(dir()+'last')
        const offline=!navigator.onLine
        const status=!session ? tr('仅本机','Local only') : offline ? tr('离线','Offline') :
            busy ? tr('同步中','Syncing') : failure ? tr('同步异常','Retry') :
            !enabled() ? tr('已暂停','Paused') : count ? tr('待同步','Pending') :
            last ? tr('已同步','Synced') : tr('准备同步','Ready')
        const summary=n ? tr('版本冲突','Conflict') : status
        open.dataset.alert=String(!!(n || failure || !durable || (session && count)))
        $('span',open).textContent=session||n?summary:tr('同步','Sync')
        open.title=summary
        state.textContent=(session?session.email+' · ':'')+status
        $('#sync-detail').textContent=[
            session ? tr('待同步 ','Pending ')+count : '',
            session && last ? tr('上次同步 ','Last sync ')+new Date(Number(last)).toLocaleString() : '',
            n ? n+tr(' 项冲突，请选择保留版本',' conflicts to resolve') : '',
            failure, !durable ? temporary : ''
        ].filter(Boolean).join(' · ')
        login.hidden=!!session
        $('#merge-label').hidden=!!session || ![...fields.keys()].some(k=>record(k,'guest').value || record(k,'guest').other.length)
        $('#sync-account').hidden=!session
        auto.checked=enabled()
        $('#sync-now').disabled=busy
    }
    async function request(path,body,token,method='POST') {
        const headers={apikey:publishable,'Content-Type':'application/json'}
        if(token) headers.Authorization='Bearer '+token
        if(path.startsWith('/rest/')) headers.Prefer='return=representation'
        const res=await fetch(project+path,{method,headers,body:body===undefined?undefined:JSON.stringify(body),
            credentials:'omit',redirect:'error',cache:'no-store',signal:AbortSignal.timeout(15000)})
        if(!res.ok) throw Object.assign(new Error('Supabase'),{status:res.status})
        const raw=await res.text()
        return raw ? JSON.parse(raw) : null
    }
    function remember(data) {
        if(!data?.access_token || !data.refresh_token || !data.user?.id) throw new Error('session')
        session={id:data.user.id,email:data.user.email,token:data.access_token,refresh:data.refresh_token,
            expires:Date.now()+data.expires_in*1000}
        put(sessionKey,JSON.stringify(session))
    }
    async function tokenFor(id) {
        async function refreshToken() {
            const s=json(sessionKey)
            if(s?.id!==id) throw new Error('session changed')
            if(s.expires>Date.now()+60000) return s.token
            const data=await request('/auth/v1/token?grant_type=refresh_token',{refresh_token:s.refresh})
            if(json(sessionKey)?.refresh!==s.refresh || data.user?.id!==id) throw new Error('session changed')
            remember(data)
            return session.token
        }
        return navigator.locks ? navigator.locks.request(sessionKey,refreshToken) : refreshToken()
    }
    function schedule(ms) {
        clearTimeout(timer)
        if(enabled()) timer=setTimeout(()=>sync(),ms)
    }
    async function sync(manual=false) {
        if(!session || busy || (!manual&&!enabled()) || !navigator.onLine) {display();return}
        const id=owner(), round=epoch
        const valid=()=>round===epoch && id===owner() && json(sessionKey)?.id===id
        busy=true
        failure=''
        display()
        let retry=false
        try {
            const token=await tokenFor(id)
            if(!valid()) return
            const table='/rest/v1/reader_items'
            const where='?report_id=eq.'+report+'&user_id=eq.'+id
            const remote=new Map()
            for(let offset=0;;offset+=500) {
                const rows=await request(table+where+'&select=field,body,rev&order=field&limit=500&offset='+offset,undefined,token,'GET')
                if(!valid()) return
                for(const r of rows) if(fields.has(r.field)) remote.set(r.field,r)
                if(rows.length<500) break
            }
            for(const k of fields.keys()) {
                const row=record(k), r=remote.get(k)
                if(r && r.rev<row.rev) continue
                if(!row.dirty) {
                    if(r && r.rev>row.rev) save(k,{value:r.body,rev:r.rev,dirty:false,other:[]})
                    continue
                }
                if(r && r.body===row.value && !row.other.length) {
                    save(k,{...row,rev:r.rev,dirty:false})
                    continue
                }
                if(r && r.rev!==row.rev && k.startsWith('note:')) {
                    const other=[...new Set([...row.other,r.body])].filter(v=>v!==row.value)
                    save(k,{...row,rev:r.rev,other})
                    continue
                }
                if(row.other.length) continue
                const rev=r?.rev || 0
                let result
                try {
                    result=r ? await request(table+where+'&field=eq.'+encodeURIComponent(k)+'&rev=eq.'+rev,
                        {body:row.value,rev:rev+1},token,'PATCH') :
                        await request(table,{report_id:report,field:k,body:row.value},token)
                } catch(e) {
                    if(e.status!==409) throw e
                    retry=true
                }
                if(!valid()) return
                if(!result?.length) {retry=true;continue}
                const latest=record(k)
                if(latest.rev<=rev) {
                    latest.rev=result[0].rev
                    latest.dirty=latest.value!==row.value || !!latest.other.length
                    save(k,latest)
                    if(latest.dirty && !latest.other.length) retry=true
                }
            }
            put(dir()+'last',String(Date.now()))
        } catch(e) {
            if(valid()) {
                if([400,401,403].includes(e.status)) {
                    failure=tr('请退出后重新登录，未同步内容留在本机','Sign out and back in. Pending changes stay on this device.')
                } else failure=tr('暂时无法同步，已保留本机修改','Sync unavailable. Changes kept locally.')
            }
        } finally {
            busy=false
            if(valid()) redraw()
            else display()
            if(retry || !valid()) schedule(1200)
        }
    }
    // JSON contains only report fields, never credentials, sync state or transcript.
    function backup(uid=owner()) {
        const items=[]
        for(const k of fields.keys()) {
            const {value,other}=record(k,uid)
            if(value || other.length) items.push({field:k,value,other})
        }
        return {format:'slices/1',report,items}
    }
    function merge(data) {
        if(data?.format!=='slices/1' || data.report!==report || !Array.isArray(data.items)) throw new Error('report')
        const seen=new Set()
        for(const {field:k,value,other} of data.items) {
            if(!fields.has(k) || seen.has(k) || !Array.isArray(other) ||
               [value,...other].some(v=>typeof v!=='string' || v.length>100000 || v.includes('\0')) ||
               (k.startsWith('saved:') && (value!=='1' || other.length))) throw new Error('field')
            seen.add(k)
        }
        for(const {field:k,value,other} of data.items) {
            const row=record(k)
            const current=row.value || value
            const versions=[...new Set([...row.other,...other,value])].filter(v=>v!==current)
            if(row.value!==current || versions.length!==row.other.length)
                save(k,{...row,value:current,other:versions,dirty:true})
        }
        redraw()
        schedule(0)
    }
    async function authenticate(register) {
        if(!login.reportValidity() || busy) return
        const email=$('#sync-email').value.trim()
        const data={email,password:password.value}
        const mergeGuest=$('#merge-guest').checked
        password.value=''
        busy=true
        message.textContent=tr('连接中…','Connecting…')
        all('button',login).forEach(b=>b.disabled=true)
        try {
            const result=await request(register?'/auth/v1/signup':'/auth/v1/token?grant_type=password',data)
            if(!result?.access_token && register) {
                message.textContent=tr('请查收确认邮件并验证后登录。若未收到，请联系项目管理员。','Check your email to confirm, or contact the project owner.')
                return
            }
            remember(result)
            epoch++
            failure=''
            message.textContent=''
            $('#merge-guest').checked=false
            put(dir()+'pause',null)
            if(mergeGuest) merge(backup('guest'))
            schedule(0)
        } catch(e) {
            message.textContent=e.status===429 ? tr('请求过于频繁，请稍后重试','Rate limited. Try again later.') :
                register ? tr('注册未完成。请检查邮箱或联系管理员开通阅读账号。','Registration failed. Check email or contact the owner.') :
                tr('登录失败，请检查网络、邮箱验证状态和密码。','Check your connection, email confirmation and password.')
        } finally {
            busy=false
            all('button',login).forEach(b=>b.disabled=false)
            redraw()
        }
    }
    function startSync() {
        open.onclick=()=>{message.textContent=''; display();box.showModal()}
        // Confirmation links can include session material. Never adopt an account from a URL.
        if(/^#(access_token|error|error_code)=/.test(location.hash)) {
            const confirmed=location.hash.startsWith('#access_token=')
            history.replaceState(null,'',location.pathname+location.search)
            open.click()
            message.textContent=confirmed ? tr('邮箱验证完成，请登录阅读账号。','Email confirmed. Sign in to your reader account.') :
                tr('验证链接无效或已过期。','Invalid or expired confirmation link.')
        }
        $('#sync-close').onclick=()=>box.close()
        box.onclose=()=>{password.value=''}
        login.onsubmit=e=>{e.preventDefault();authenticate(false)}
        $('#sync-register').onclick=()=>authenticate(true)
        auto.onchange=()=>{
            put(dir()+'pause',auto.checked?null:'1')
            epoch++
            display()
            schedule(0)
        }
        $('#sync-now').onclick=()=>sync(true)
        $('#sync-out').onclick=()=>{
            const token=session.token
            epoch++
            session=null
            put(sessionKey,null)
            failure=''
            message.textContent=tr('已退出。此账号的离线数据会在下次登录时恢复。','Signed out. Sign back in for this account’s local data.')
            $('#sync-email').value=''
            redraw()
            request('/auth/v1/logout?scope=local',undefined,token).catch(()=>{})
        }
        $('#sync-export').onclick=()=>{
            const blob=new Blob([JSON.stringify(backup(),null,2)],{type:'application/json'})
            const a=link(URL.createObjectURL(blob),'')
            a.download='slices-'+report+'.json'
            a.click()
            setTimeout(()=>URL.revokeObjectURL(a.href),3000)
        }
        const file=$('#sync-file')
        $('#sync-import').onclick=()=>file.click()
        file.onchange=async()=>{
            const f=file.files[0], uid=owner()
            if(!f) return
            file.value=''
            try {
                if(f.size>16*1024*1024) throw new Error('size')
                const data=JSON.parse(await f.text())
                if(uid!==owner()) return
                if(session && !confirm(tr('恢复到当前账号？同步开启时会上传合并结果。','Restore to this account? Sync will upload merged changes.'))) return
                merge(data)
                message.textContent=tr('已合并备份。','Backup merged.')
            } catch {message.textContent=tr('无法恢复，请检查文件格式、大小和报告编号。','Check the file format, size and report ID.')}
        }
        window.addEventListener('storage',e=>{
            if(e.key===sessionKey || !e.key) {
                const next=json(sessionKey)
                if(next?.id!==session?.id) {epoch++;failure=''}
                session=next
            } else if(!e.key.startsWith(dir())) return
            redraw()
        })
        window.addEventListener('online',()=>{display();schedule(0)})
        window.addEventListener('offline',display)
        document.addEventListener('visibilitychange',()=>{if(!document.hidden) schedule(100)})
        setInterval(()=>{if(!document.hidden && enabled()) sync()},30000)
        display()
        schedule(0)
    }
    return {read,write,startSync}
}
