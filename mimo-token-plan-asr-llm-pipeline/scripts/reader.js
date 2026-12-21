(() => {
'use strict'
const $ = (selector, root = document) => root.querySelector(selector)
const all = (selector, root = document) => Array.from(root.querySelectorAll(selector))
const tr = (cn, en) => document.documentElement.lang.startsWith('zh') ? cn : en
const page = document.body
const chapters = all('.chapter-section')
const talks = all('.talk-chapter')
const library = [...chapters,...talks]
const talkLabel = tr('深度访谈精编','Interview')
// Preserve all legacy chapter keys even when the two tables of contents differ.
const itemKey = i => i<chapters.length ? i : 'interview:'+library[i].dataset.index
const itemLabel = i => (i<chapters.length ? '' : talkLabel+' · ')+title(i)
const saved = i => read('saved:'+itemKey(i))
const noteFor = i => read('note:'+itemKey(i))
const tiles = all('.tile')
const windows = new Map(all('.entry').map(el => [el.dataset.window, el]))
const title = i => $('h2', library[i]).textContent
const number = i => String(i+1).padStart(2,'0')
const key = 'slices-v1:' + page.dataset.report + ':'
const memory = new Map()
let current = 0, active = 0, mode = 'copy', onlySaved = false
function read(k) {
    if (memory.has(k)) return memory.get(k)
    try { return localStorage.getItem(key+k) || '' } catch { return '' }
}
function write(k,v) {
    memory.set(k,v)
    try {
        if (v) localStorage.setItem(key+k,v)
        else localStorage.removeItem(key+k)
        return true
    } catch { return false }
}
function tag(type, cls, text) {
    const el = document.createElement(type)
    el.className = cls
    if (text) el.textContent = text
    return el
}
function button(cls, text, action) {
    const el = tag('button',cls,text)
    el.onclick = action
    return el
}
function link(href, text, cls='') {
    const el = tag('a',cls,text)
    el.href = href
    return el
}
function pressed(el, value) {
    el.setAttribute('aria-pressed',String(value))
}
function bookmark(i) {
    const b = button('mark','',() => {
        const stored = write('saved:'+itemKey(i), saved(i) ? '' : '1')
        refresh()
        if (!stored) {
            const notice = $('#storage-warning') || tag('p','warning',tr('收藏仅本次有效','Bookmarks are temporary'))
            notice.id = 'storage-warning'
            notice.setAttribute('role','status')
            $('.mast').after(notice)
        }
    })
    b.dataset.mark = i
    b.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24"><use href="#bookmark"/></svg>'
    return b
}
function refresh() {
    const shelf = $('#saved-talks')
    const rows = []
    if(onlySaved) talks.forEach((talk,k)=>{
        const i=chapters.length+k
        if(!saved(i)) return
        const row=tag('div','saved-talk')
        row.append(link('#'+talk.id,itemLabel(i)),bookmark(i))
        rows.push(row)
    })
    shelf.replaceChildren(...rows)
    shelf.hidden=!rows.length
    all('.mark').forEach(b => {
        const i = Number(b.dataset.mark), yes = !!saved(i)
        pressed(b,yes)
        b.title = yes ? tr('取消收藏','Remove bookmark') : tr('收藏本章','Bookmark')
        b.setAttribute('aria-label', b.title+' · '+title(i))
    })
    tiles.forEach((t,i) => t.hidden = onlySaved && !saved(i))
    $('#empty').hidden = rows.length>0 || tiles.some(t => !t.hidden)
    $('#wall').classList.toggle('filtered',onlySaved)
    pressed($('#all'),!onlySaved)
    pressed($('#saved'),onlySaved)
}
$('#saved').onclick = () => { onlySaved=true; refresh() }
$('#all').onclick = () => { onlySaved=false; refresh() }
$('#layout').onclick = e => {
    const list = $('#wall').classList.toggle('list')
    e.currentTarget.textContent = list ? tr('卡片','Grid') : tr('列表','List')
}
$('#logo').innerHTML = art(4,'logo')
$('#wire').innerHTML = wire()
tiles.forEach((t,i) => {
    $('.pic', t).innerHTML = art(i%5,i)
    t.append(bookmark(i))
    $('.chapter-meta',chapters[i]).append(bookmark(i))
})
talks.forEach((talk,i)=>$('.chapter-meta',talk).append(bookmark(chapters.length+i)))
// Highlight one complete clause without changing the underlying text or its order.
all('.summary-card p').forEach(p=>{
    const text=p.textContent
    const clause=text.split(/[。！？，；]/).filter(s=>s.length>=10 && s.length<=40).pop()
    if(!clause) return
    const at=text.lastIndexOf(clause)
    p.replaceChildren(text.slice(0,at),tag('span','marked-line',clause),text.slice(at+clause.length))
})
function entryLink(entry) {
    const a = link('#time-'+entry.dataset.window,'','result')
    a.append(tag('time','',entry.dataset.window),tag('span','',$('summary span',entry).textContent))
    return a
}
function showSources(list) {
    $('#sources').replaceChildren(...list.map(entryLink))
    $('#refs').showModal()
}
function sideNote(entry) {
    const quote = $('blockquote',entry)
    const contents = quote ? quote.cloneNode(true) : tag('p','',$('summary span',entry).textContent || entry.dataset.window)
    $('#proof').replaceChildren(contents,link('#time-'+entry.dataset.window,entry.dataset.window+' ↗'))
}
// Keep the complete declared source set. A chapter-wide reference is not a sentence timestamp.
function cite(el) {
    const list = [...new Set(el.dataset.sourceWindows.split(' '))].map(w => windows.get(w)).filter(Boolean)
    if (!list.length) return
    const label = list.length===1 ? list[0].dataset.window : list.length+tr(' 段来源',' sources')
    const b = button('cite',label+' ↗',() => {
        if (list.length === 1 && el.closest('.copy') && innerWidth>=1024) {
            sideNote(list[0])
            all('.cite.active').forEach(node=>node.classList.remove('active'))
            b.classList.add('active')
        } else showSources(list)
    })
    if(el.matches('.plain')) el.after(b)
    else el.append(b)
}
all('.summary-card, .plain, .insight-grid li, .interpretation-card, .editorial-visual [data-source-windows], .one-line-overview, #ideas>p').forEach(cite)
const note = $('#note')
const temporary = tr('仅本次有效，请导出','Temporary · export to keep')
note.oninput = () => {
    $('#status').textContent = write('note:'+itemKey(active),note.value) ? tr('已保存到本机','Saved locally') : temporary
}
$('#export').onclick = () => {
    const body = library.map((el,i) => {
        const text = noteFor(i)
        const span = tiles[i] ? $('.id time',tiles[i]) : $('.chapter-meta time',el)
        return text ? '## '+itemLabel(i)+' · '+span.textContent+'\n\n'+text : ''
    }).filter(Boolean).join('\n\n')
    if (!body) { note.focus(); $('#status').textContent=tr('请先写下笔记','Write a note first'); return }
    const blob = new Blob(['# '+document.title+'\n\n'+body],{type:'text/markdown;charset=utf-8'})
    const a = link(URL.createObjectURL(blob),'')
    a.download = tr('阅读笔记.md','Notes.md')
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
let size = 17
$('#font').onclick = () => {
    size = size===21 ? 17 : size+2
    $('#reader').style.setProperty('--reading',size+'px')
}
function setMode(next) {
    mode=next
    const box=$('#notes')
    if(mode==='notes') $('.center').append(box)
    else $('.margin').append(box)
    $('label',box).textContent=tr('本章笔记','Chapter notes')+(mode==='notes'?' · '+title(active):'')
    $('#reader').dataset.mode=mode
    all('.tabs [data-mode]').forEach(b=>pressed(b,b.dataset.mode===mode))
    if (mode==='notes') note.focus({preventScroll:true})
}
all('.tabs [data-mode]').forEach(b => b.onclick=() => {setMode(b.dataset.mode);scrollTo(0,0)})
function select(i) {
    current=i
    $('#reading').href='#read-'+(i+1)
    all('#reader nav a, #topics a').forEach(a => a.setAttribute('aria-current',String(a.hash===$('#reading').hash)))
}
function renderChapter(i,entry,turn,openNote) {
    active=i
    const chapter=library[i], isTalk=i>=chapters.length
    if (isTalk) {
        $('#talk-link').href='#'+chapter.id
        all('.talk-menu a').forEach(a=>a.setAttribute('aria-current',String(a.hash==='#'+chapter.id)))
        $('.proof strong').textContent=tr('本章话题','In this chapter')
        $('#proof').replaceChildren(...all('h3',chapter).map(h=>link('#'+h.nextElementSibling.id,h.textContent)))
    } else select(i)
    $('.tabs [data-mode=copy]').textContent=isTalk ? tr('访谈正文','Dialogue') : tr('章节精读','Current chapter')
    $('.tabs [data-mode=timeline]').hidden=isTalk
    library.forEach(el => el.hidden=el!==chapter)
    $('.mobile-chapter-nav').open=false
    note.value=noteFor(i)
    $('#status').textContent=tr('保存在本机','Stored locally')
    all('.cite.active').forEach(b=>b.classList.remove('active'))
    if(!isTalk) {
        $('.proof strong').textContent=tr('阅读旁注','Sources')
        const first = $('.evidence a',chapter)
        sideNote(entry || (first && windows.get(first.hash.slice(6))) || $('.entry',chapter))
    }
    setMode(openNote ? 'notes' : entry ? 'timeline' : 'copy')
    const selected = $('.rail '+(isTalk?'.talk-menu':'nav:not(.talk-menu)')+' a[aria-current=true]')
    if(selected) $('.rail').scrollTop=Math.max(0,selected.offsetTop-140)
    if (turn) {
        const entry=windows.get($('time',turn).textContent)
        if(entry) $('.exchange',entry).href='#'+turn.id
        turn.focus({preventScroll:true})
        turn.scrollIntoView({block:'start'})
    } else if (entry) {
        entry.open=true
        $('summary',entry).focus({preventScroll:true})
        entry.scrollIntoView({block:'start'})
    } else {
        scrollTo(0,0)
    }
}
const palette=['#08685a','#6049b2','#ac481d','#286db3','#805a0d']
function explore(i) {
    select(i)
    const restoreFocus=!!document.activeElement.closest('#map')
    const map=$('#map'), feature=$('#feature'), chapter=chapters[i]
    const start=Math.floor(i/5)*5, group=chapters.slice(start,start+5)
    const coords=[[],[[50,18]],[[20,28],[78,70]],[[20,30],[75,18],[60,81]],
        [[22,24],[76,23],[74,76],[21,76]],[[22,25],[65,17],[81,51],[58,81],[19,72]]][group.length]
    const lines=coords.map(([x,y],k)=>'<path d="M48 48 Q'+x+' 48 '+x+' '+y+'" fill="none" stroke="'+palette[k]+'" opacity=".64" stroke-width=".24"/>')
    map.innerHTML='<svg class="paths" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">'+lines.join('')+'</svg>'
    const hub=tag('div','hub',tr('主题','Topics'))
    hub.append(tag('small','',number(start)+' – '+number(start+group.length-1)))
    map.append(hub)
    group.forEach((section,k) => {
        const idx=start+k, node=button('node','',()=>explore(idx))
        node.style.left=coords[k][0]+'%'
        node.style.top=coords[k][1]+'%'
        node.style.setProperty('--node',palette[k])
        pressed(node,idx===i)
        node.title=title(idx)
        node.setAttribute('aria-label',node.title)
        const icon=tag('span','')
        icon.innerHTML=symbol(k)
        node.append(icon,tag('b','',node.title))
        map.append(node)
    })
    const move=tag('div','move')
    if(chapters.length>1) {
        for(const n of [-1,1]) {
            const b=button('',n===1?'→':'←',()=>explore((i+n+chapters.length)%chapters.length))
            b.setAttribute('aria-label',n===1?tr('下一主题','Next topic'):tr('上一主题','Previous topic'))
            move.append(b)
        }
        map.append(move)
    }
    const head=tag('div','chapter-meta','TOPIC　'+number(i)+' / '+number(chapters.length-1))
    head.append(bookmark(i))
    const lead=$('.summary-card p, .plain',chapter).textContent
    feature.replaceChildren(head,tag('h2','',title(i)),tag('p','',lead),tag('small','',tr('相关片段','Related moments')))
    all('.evidence a',chapter).slice(0,2).forEach(a=>feature.append(a.cloneNode(true)))
    const read=link('#read-'+(i+1),tr('阅读本章　→','Read chapter　→'),'primary')
    feature.append(read)
    refresh()
    if (restoreFocus) $('.node[aria-pressed=true]').focus({preventScroll:true})
}
const search=$('#find input')
const overview=all('.one-line-overview, #ideas>p, .insight-grid li, .interpretation-card').map((el,i)=>{
    el.id='insight-'+(i+1)
    return {href:'#'+el.id,name:$('h3',el)?.textContent || tr('核心观点','Core insights'),
            body:($('p',el)||el).textContent,preview:true}
})
const dialogues=talks.flatMap(talk=>all('h3,.turn',talk).map(el=>{
    if(el.matches('h3')) return {name:el.textContent,href:'#'+el.nextElementSibling.id,body:''}
    const time=$('time',el).textContent
    const speaker=$('b',el).textContent
    return {name:time+' · '+speaker,href:'#'+el.id,body:$('.speech',el).textContent,preview:true}
}))
const index=chapters.flatMap((el,i)=>[
    {name:title(i), href:'#read-'+(i+1), body:$('.copy',el).textContent},
    ...all('.entry',el).map(entry=>({entry,body:entry.textContent}))
])
function hits() {
    const q=search.value.trim().toLowerCase()
    const nodes=[]
    const matches=r=>(r.body+' '+(r.name||'')).toLowerCase().includes(q)
    function group(label,items) {
        const results=items.filter(matches)
        if(!results.length) return
        nodes.push(tag('h3','',label+' · '+results.length))
        for(const r of results) {
            if(r.entry){ nodes.push(entryLink(r.entry)); continue }
            const a=link(r.href,r.name,'result topic')
            if(r.preview) {
                const start=Math.max(0,r.body.toLowerCase().indexOf(q)-22)
                a.append(tag('span','snippet',(start?'…':'')+r.body.slice(start,start+82)+(start+82<r.body.length?'…':'')))
            }
            nodes.push(a)
        }
    }
    group(tr('我的笔记','Notes'),library.flatMap((el,i)=>noteFor(i) ? [
        {name:itemLabel(i),href:'#note-'+el.id,body:noteFor(i),preview:true}
    ] : []))
    group(tr('章节精读','Read'),index.filter(r=>!r.entry))
    group(talkLabel,[
        ...talks.map((el,k)=>({name:title(chapters.length+k),href:'#'+el.id,body:''})),
        ...(q ? dialogues : [])
    ])
    if(q) group(tr('首页','Home'),overview)
    group(tr('时间段解读','Timeline'),index.filter(r=>r.entry))
    $('#hits').replaceChildren(...(nodes.length?nodes:[tag('p','',tr('未找到相关内容','No matches'))]))
    $('#find').scrollTop=0
}
$('.search').onclick=()=>{ hits();$('#find').showModal();search.focus();search.select() }
search.oninput=hits
document.addEventListener('keydown',e=>{
    if (e.altKey || e.metaKey || e.ctrlKey || e.target.closest('input,textarea,dialog')) return
    if(e.key==='/'){e.preventDefault();$('.search').click()}
    if(page.dataset.view==='atlas' && ['ArrowRight','ArrowLeft'].includes(e.key)){
        e.preventDefault()
        explore((current+(e.key==='ArrowRight'?1:-1)+chapters.length)%chapters.length)
        $('.node[aria-pressed=true]').focus({preventScroll:true})
    }
})
function route() {
    const hash=location.hash
    const entry=hash.startsWith('#time-') && windows.get(hash.slice(6))
    const turn=hash.startsWith('#turn-') && document.getElementById(hash.slice(1))
    const openNote=hash.startsWith('#note-')
    const target=hash==='#interview' ? talks[0] : library.find(el=>el.id===hash.slice(openNote?6:1))
    const item=entry ? entry.closest('.chapter-section') : turn ? turn.closest('.talk-chapter') : target
    const i=library.indexOf(item)
    const view=hash==='#atlas'?'atlas':i<0?'home':i<chapters.length?'reader':'interview'
    page.dataset.view=view
    all('.mast nav a').forEach(a=>{
        const destination=a.id==='reading'?'reader':a.id==='talk-link'?'interview':a.hash.slice(1)
        a.setAttribute('aria-current',String(view===destination))
    })
    if(i>=0) renderChapter(i,entry,turn,openNote)
    else {
        if(view==='atlas') explore(current)
        if(hash==='#ideas' || overview.some(r=>r.href===hash)) document.getElementById(hash.slice(1)).scrollIntoView()
        else scrollTo(0,0)
    }
}
document.addEventListener('click',e=>{
    const a=e.target.closest('a[href^="#"]')
    if(!a || a.hash==='#main' || e.ctrlKey || e.metaKey || e.shiftKey) return
    const dialog=a.closest('dialog')
    if(dialog) dialog.close()
    if(a.closest('.turn')) {
        const entry=windows.get(a.hash.slice(6))
        if(entry) $('.exchange',entry).href='#'+a.closest('.turn').id
    }
    if(a.hash===location.hash){e.preventDefault();route()}
})
window.addEventListener('hashchange',route)
refresh()
page.classList.add('ready')
route()

// Fixed geometric illustrations. Only numeric palette indices and internal SVG IDs enter the markup.
function art(i, id){
 const many=(n,f)=>Array.from({length:n},(_,k)=>f(k)).join('')
 let ink='#1b1c24',light=['#e4dbff','#fff1c6','#ffedcf','#e4f9ff','#f5fbc7'][i],g=''
 if(i===0)g=many(13,k=>`<g transform="translate(124 ${172-9*k}) rotate(${(k-6)*2.1})"><path d="M-93 0L0 43 93 0V6L0 51 -93 6Z" fill="${ink}"/><path d="M-93 0L0 -44 93 0 0 44Z" fill="var(--c)" stroke="${ink}" stroke-width="2"/><path d="M0 44L93 0 93 6 0 51Z" fill="${light}" stroke="${ink}" stroke-width="1.6"/></g>`)+`<ellipse cx="114" cy="63" rx="30" ry="11" transform="rotate(12 114 63)" fill="#342a5b"/><circle cx="122" cy="46" r="24" fill="url(#ball${id})" stroke="${ink}" stroke-width="2"/>`
 if(i===1)g=`<g transform="translate(120 123) rotate(-35)">`+many(15,k=>`<ellipse rx="102" ry="42" transform="rotate(${12*k})" stroke="${ink}" stroke-width="1.85" fill="none"/>`)+`</g><circle cx="120" cy="123" r="32" fill="url(#ball${id})" stroke="${ink}" stroke-width="2"/><circle cx="196" cy="55" r="11" fill="${light}" stroke="${ink}" stroke-width="2"/>`
 if(i===2)g=many(7,k=>`<g transform="translate(${36+k*23} ${173-k*21})"><path d="M0 0l54 24 23-11v23l-23 11L0 23z" fill="${ink}" stroke="${ink}" stroke-width="2"/><path d="M0 0l23-11 54 24-23 11Z" stroke="${ink}" stroke-width="2" fill="${light}"/><path d="M54 24l23-11v23L54 47Z" stroke="${ink}" stroke-width="2" fill="var(--c)"/></g>`)
 if(i===3)g=many(17,k=>`<rect x="57" y="32" width="133" height="177" rx="29" stroke="${ink}" stroke-width="1.9" transform="rotate(${k*8-24} 120 120)" fill="${k%2?light:'var(--c)'}"/>`)+`<path d="M50 122h128M87 91h90M113 61h45" stroke="${ink}" stroke-width="7" transform="rotate(14 120 120)"/>`
 if(i===4)g=many(24,k=>`<path d="M120 120Q82 16 120 17Q152 32 120 120Z" fill="${k%2?ink:light}" stroke="${ink}" stroke-width="2" transform="rotate(${k*15} 120 120)"/>`)+`<circle cx="120" cy="120" r="28" fill="url(#ball${id})" stroke="${ink}" stroke-width="2"/>`
 return `<svg aria-hidden="true" viewBox="0 0 250 240"><defs><radialGradient id="ball${id}" cx=".31" cy=".22" r=".8"><stop stop-color="white"/><stop offset=".38" stop-color="${light}"/><stop offset=".89" stop-color="${['#5f48c8','#ff591e','#ea7635','#349fe6','#4f8734'][i]}"/><stop offset="1" stop-color="#2d242e"/></radialGradient></defs>${g}</svg>`
}
function symbol(i){
 let lines=''
 for(let n=0;n<26;n++){
 let a=n*180/26,z=n/25
 lines+=[`<ellipse cx="60" cy="60" rx="50" ry="19" transform="rotate(${a} 60 60)"/>`,`<ellipse cx="60" cy="${18+84*z}" rx="${15+35*Math.sin(z*Math.PI)}" ry="11" transform="rotate(-28 60 60)"/>`,`<rect x="${10+n*1.4}" y="${10+n*1.4}" width="${100-n*2.8}" height="${100-n*2.8}" transform="rotate(${n*3.5} 60 60)"/>`,`<ellipse cx="60" cy="60" rx="${49-18*z}" ry="${46-38*z}" transform="rotate(${a+z*50} 60 60)"/>`,`<circle cx="${60+21*Math.cos(a*2*Math.PI/180)}" cy="${60+21*Math.sin(a*2*Math.PI/180)}" r="${25+5*Math.sin(6*a*Math.PI/180)}"/>`][i]
 }
 return `<svg viewBox="0 0 120 120" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.45" width="100%">${lines}</svg>`
}
function wire(){
let waves=''
for(let i=0;i<53;i++){
let d=''
for(let n=0;n<210;n++){
const x=n*1.6,y=80+i*.99-66*Math.exp(-(((x-164-i*1.4)/48)**2))*(.58+.42*Math.cos(i*.07)) -32*Math.exp(-(((x-67+i*1.4)/47)**2))+6*Math.sin(n*.09+i*.13)
d+=(n?' L':'M')+x.toFixed(1)+' '+y.toFixed(1)
}
waves+=`<path d="${d}" stroke="#5046c7" fill="none" stroke-width=".94"/>`
}
return `<svg width="100%" viewBox="0 0 300 124" aria-hidden="true"><circle cx="96" cy="31" r="21" fill="#fe916b"/>${waves}</svg>`
}

})()
