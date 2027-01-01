// 各主题共享的语言标签、投影与行内身份标记；正文始终来自 JSON 字符串。
#let labels = (
  "zh-Hans": (title: "群聊日常分析看板", log: "分析日志", messages: "本期消息数", members: "活跃成员数", emoji: "表情互动", characters: "本期字数累计", peak: "峰值活跃时间段", activity: "分时活跃度", topics: "话题总结", portraits: "群友画像", quotes: "今日圣经", review: "群聊锐评", verdict: "Miku 综合点评", participants: "参与成员", reason: "AI 锐评"),
  "zh-Hant": (title: "群聊日常分析看板", log: "分析日誌", messages: "本期訊息數", members: "活躍成員數", emoji: "表情互動", characters: "本期字數累計", peak: "峰值活躍時段", activity: "分時活躍度", topics: "話題總結", portraits: "群友畫像", quotes: "今日聖經", review: "群聊銳評", verdict: "Miku 綜合點評", participants: "參與成員", reason: "AI 銳評"),
  "en": (title: "Group Chat Daily Report", log: "Analysis Log", messages: "Messages", members: "Active Members", emoji: "Emoji Reactions", characters: "Characters", peak: "Peak Activity Window", activity: "Hourly Activity", topics: "Topics", portraits: "Member Portraits", quotes: "Quote of the Day", review: "Chat Review", verdict: "Miku's Verdict", participants: "Participants", reason: "AI Review"),
  "ja": (title: "グループチャット日報", log: "分析ログ", messages: "メッセージ数", members: "アクティブメンバー数", emoji: "絵文字リアクション", characters: "累計文字数", peak: "ピーク時間帯", activity: "時間帯別のアクティビティ", topics: "トピックまとめ", portraits: "メンバープロフィール", quotes: "今日の聖書", review: "グループ辛口レビュー", verdict: "ミクの総評", participants: "参加メンバー", reason: "AI コメント"),
)
#let words(d) = labels.at(d.language, default: labels.at("zh-Hans"))
// 日期置于峰值卡的小字号标签中，避免挤压大字号的时段。
#let peak-label(d, label) = if d.at("peak_date", default: "") != "" {
  label + " · " + d.peak_date
} else { label }
// 保留每个实际小时的先后顺序；仅旧版数据按钟点合计。所有行使用同一纵轴尺度。
#let activity-rows(t, d, draw, fill: black, size: 14) = {
  let rows = d.at("activity_rows", default: ())
  if rows.len() == 0 {
    let labels = range(d.hours.len()).map(i => (if i < 10 {"0"} else {""}) + str(i))
    rows = ((caption: "", labels: labels, counts: d.hours),)
  }
  let highest = if "activity_max" in d { calc.max(1, d.activity_max) } else { calc.max(1, ..rows.first().counts) }
  let caption(value, weight) = if value != "" {
    block(width: 100%, inset: (x: 8*t.u, bottom: 10*t.u))[
      #set par(leading: .35em)
      #text(size: size*t.u, weight: weight, fill: fill, value)
    ]
  }
  caption(d.at("period", default: ""), 400)
  for (i, row) in rows.enumerate() {
    if i > 0 { v(18*t.u) }
    caption(row.caption, 600)
    draw(row, highest)
  }
}
// 卡片投影复用本地 SVG 滤镜；尺寸来自实际排版测量，不影响正文的流式高度。
#let shadow(t,body,radius:12,dy:8,blur:24,color:rgb("2a9d95").transparentize(96%)) = {
  let draw(measured) = {
    let w=measured.width/t.u
    let h=measured.height/t.u
    let pad=blur*2+calc.abs(dy)
    // 保留原画布与像素对齐；三倍标准差外另留两像素，覆盖小半径滤镜的离散舍入。
    let spread=calc.ceil(blur*1.5)+2
    let fx=calc.max(0,pad - spread)
    let fy=calc.max(0,pad+dy - spread)
    let fw=calc.min(w+2*pad,pad+w+spread) - fx
    let fh=calc.min(h+2*pad,pad+dy+h+spread) - fy
    let svg="<svg xmlns='http://www.w3.org/2000/svg' width='"+str(w+2*pad)+"' height='"+str(h+2*pad)+"' viewBox='0 0 "+str(w+2*pad)+" "+str(h+2*pad)+"'><defs><filter id='s' filterUnits='userSpaceOnUse' x='"+str(fx)+"' y='"+str(fy)+"' width='"+str(fw)+"' height='"+str(fh)+"'><feGaussianBlur stdDeviation='"+str(blur/2)+"'/></filter></defs><rect x='"+str(pad)+"' y='"+str(pad+dy)+"' width='"+str(w)+"' height='"+str(h)+"' rx='"+str(radius)+"' fill='"+color.to-hex()+"' filter='url(#s)'/></svg>"
    [#place(top+left,dx:-pad*t.u,dy:-pad*t.u,image(bytes(svg),format:"svg",width:(w+2*pad)*t.u,height:(h+2*pad)*t.u))#body]
  }
  // 固定尺寸直接绘制，避免嵌套测量复制整棵布局；自适应内容仍按原约束测量。
  let fields=if body.func()==block or body.func()==box {body.fields()}else{(:)}
  let width=fields.at("width",default:auto)
  let height=fields.at("height",default:auto)
  if type(width)==relative and width.ratio==0% and type(height)==relative and height.ratio==0% {
    context draw((width:width.length.to-absolute(),height:height.length.to-absolute()))
  }else if type(width)==relative and width.ratio==0% {
    context draw(measure(body,width:width.length))
  }else if type(width)==relative and type(height)==relative and height.ratio==0% {
    layout(size=>draw((width:width.ratio*size.width+width.length.to-absolute(),height:height.length.to-absolute())))
  }else{
    layout(size=>draw(measure(body,width:size.width)))
  }
}
#let avatar(t, path, size: 40) = box(width: size*t.u, height: size*t.u, radius: 50%, clip: true, fill: t.soft, stroke: 2*t.u + t.border)[
  #if path != "" { image(path, width: size*t.u, height: size*t.u, fit: "cover") } else { align(center + horizon, text(fill: t.accent)[?]) }
]
#let runs(t, parts) = {
  for part in parts {
    if part.avatar != "" {
      box(inset: (x: 3*t.u, y: 1*t.u), radius: 8*t.u, fill: t.soft)[#avatar(t, part.avatar, size: 16)#if part.text != "" { h(3*t.u); text(size: 0.9em, part.text) }]
    } else {
      let lines = part.text.split("\n")
      for (i, value) in lines.enumerate() { if i > 0 { linebreak() }; value }
    }
  }
}
