(() => {
'use strict'
const $ = (selector, root = document) => root.querySelector(selector)
const all = (selector, root = document) => Array.from(root.querySelectorAll(selector))
const tr = (cn, en) => document.documentElement.lang.startsWith('zh') ? cn : en
const page = document.body
const chapters = all('.chapter-section')
const tiles = all('.tile')
const windows = new Map(all('.entry').map(el => [el.dataset.window, el]))
const title = i => $('h2', chapters[i]).textContent
const number = i => String(i+1).padStart(2,'0')
const key = 'slices-v1:' + page.dataset.report + ':'
const memory = new Map()
let current = 0, mode = 'copy', onlySaved = false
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
        const stored = write('saved:'+i, read('saved:'+i) ? '' : '1')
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
    all('.mark').forEach(b => {
        const i = Number(b.dataset.mark), yes = !!read('saved:'+i)
        pressed(b,yes)
        b.title = yes ? tr('取消收藏','Remove bookmark') : tr('收藏本章','Bookmark')
        b.setAttribute('aria-label', b.title+' · '+title(i))
    })
    tiles.forEach((t,i) => t.hidden = onlySaved && !read('saved:'+i))
    $('#empty').hidden = tiles.some(t => !t.hidden)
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
    $('#status').textContent = write('note:'+current,note.value) ? tr('已保存到本机','Saved locally') : temporary
}
$('#export').onclick = () => {
    const body = chapters.map((el,i) => {
        const text = read('note:'+i)
        return text ? '## '+title(i)+' · '+$('.id time',tiles[i]).textContent+'\n\n'+text : ''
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
    $('label',box).textContent=tr('本章笔记','Chapter notes')+(mode==='notes'?' · '+title(current):'')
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
function renderChapter(i,entry) {
    select(i)
    const chapter=chapters[i]
    chapters.forEach(el => el.hidden=el!==chapter)
    $('.mobile-chapter-nav').open=false
    note.value=read('note:'+i)
    $('#status').textContent=tr('保存在本机','Stored locally')
    all('.cite.active').forEach(b=>b.classList.remove('active'))
    const first = $('.evidence a',chapter)
    sideNote(entry || (first && windows.get(first.hash.slice(6))) || $('.entry',chapter))
    setMode(entry ? 'timeline' : 'copy')
    if (entry) {
        entry.open=true
        $('summary',entry).focus({preventScroll:true})
        entry.scrollIntoView({block:'start'})
    } else {
        scrollTo(0,0)
        const active = $('.rail [aria-current=true]')
        $('.rail').scrollTop = active.offsetTop > $('.rail').clientHeight-90 ? active.offsetTop-100 : 0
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
const index=chapters.flatMap((el,i)=>[
    {name:title(i), href:'#read-'+(i+1), body:$('.copy',el).textContent},
    ...all('.entry',el).map(entry=>({entry,body:entry.textContent}))
])
function hits() {
    const q=search.value.trim().toLowerCase()
    const results=index.filter(item=>(item.body+' '+(item.name||'')).toLowerCase().includes(q))
    const nodes=results.map(r=>r.entry ? entryLink(r.entry) : link(r.href,r.name,'result topic'))
    $('#hits').replaceChildren(...(nodes.length?nodes:[tag('p','',tr('未找到相关内容','No matches'))]))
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
    const i=entry ? +entry.closest('.chapter-section').dataset.index-1 : Number(hash.slice(6))-1
    const view=hash==='#atlas'?'atlas':((hash.startsWith('#read-') || entry) && chapters[i])?'reader':'home'
    page.dataset.view=view
    all('.mast nav a').forEach((a,k)=>a.setAttribute('aria-current',String(view===['home','reader','atlas'][k])))
    if(view==='reader') renderChapter(i,entry)
    else {
        if(view==='atlas') explore(current)
        if(hash==='#ideas') $('#ideas').scrollIntoView()
        else scrollTo(0,0)
    }
}
document.addEventListener('click',e=>{
    const a=e.target.closest('a[href^="#"]')
    if(!a || a.hash==='#main' || e.ctrlKey || e.metaKey || e.shiftKey) return
    const dialog=a.closest('dialog')
    if(dialog) dialog.close()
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
