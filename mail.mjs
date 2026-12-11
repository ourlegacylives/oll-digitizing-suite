const escape = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const base='https://app.sprocket.media';
const brand = v => escape(v).replace(/\bSprocket\.(?![a-z])/g,'Sprocket<span style="color:#B9F64A;">.</span>');
export function template(kind,name,detail='') {
 const first=String(name||'').trim().split(/\s+/)[0]||'there';
 const content={
 welcome:['Welcome to Sprocket.','Welcome to Sprocket.',["We're glad you're here.","Sprocket. is your space to create, connect and discover new opportunities. Whether you're bringing an idea to life or finding the right people to work with, this is where it all comes together.","Your next move is yours to make."],'Get started'],
 application:['New application on Sprocket.','Someone applied to your listing.',[`You have a new application for ${detail}. Open Network to review the applicant’s business card.`],'Review applications'],
 receipt:['Application received.','Your application is in.',[`You applied for ${detail}. The listing owner can now review your public business card.`],'Open Sprocket.'],
 password:['Your Sprocket. password changed.','Your password has changed.',['If you did not make this change, contact the Sprocket. support team immediately.'],'Open Sprocket.']
 }[kind];
 if(!content)throw Error('Unknown email type');
 const [subject,title,paragraphs,cta]=content;
 const footer=kind==='welcome'?'You received this email because you created a Sprocket. account.':'This is an automated account or activity notification from Sprocket.';
 return {subject,text:`${title}\n\nHey ${first},\n\n${paragraphs.join('\n\n')}\n\n${cta}: ${base}/\n\nThe Sprocket. team\n${footer}`,html:`<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark"><title>${escape(subject)}</title></head>
<body style="margin:0;background:#141913;color:#f3f6ef;font-family:Arial,Helvetica,sans-serif;-webkit-text-size-adjust:100%;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#141913"><tr><td align="center" style="padding:48px 24px;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:540px;text-align:left;"><tr><td>
<table role="presentation" cellspacing="0" cellpadding="0"><tr><td style="padding-right:10px;"><img src="https://app.sprocket.media/logo.png" width="48" height="43" alt="" style="display:block;border:0;"></td><td style="font-size:30px;font-weight:700;letter-spacing:-1.6px;color:#f3f6ef;">Sprocket<span style="color:#B9F64A;">.</span></td></tr></table>
<h1 style="font-size:40px;line-height:1.12;letter-spacing:-1.6px;margin:56px 0 28px;color:#f3f6ef;">${brand(title)}</h1>
<div style="font-size:17px;line-height:1.65;color:#c5cec0;"><p style="margin:0 0 18px;">Hey ${escape(first)},</p>${paragraphs.map((v,i)=>`<p style="margin:0 0 22px;${kind==='welcome'&&i===2?'color:#B9F64A;':''}">${brand(v)}</p>`).join('')}</div>
<table role="presentation" cellspacing="0" cellpadding="0"><tr><td bgcolor="#B9F64A" style="border-radius:6px;"><a href="https://app.sprocket.media/" style="display:inline-block;padding:16px 26px;color:#141913;font-size:16px;font-weight:bold;text-decoration:none;">${brand(cta)} &rarr;</a></td></tr></table>
<p style="font-size:16px;line-height:1.65;color:#c5cec0;margin:38px 0 0;">See you around,<br><strong style="color:#f3f6ef;">The Sprocket<span style="color:#B9F64A;">.</span> team</strong></p>
<p style="border-top:1px solid #30392b;padding-top:22px;margin:52px 0 0;font-size:12px;line-height:1.8;color:#aab5a5;">&copy; ${new Date().getUTCFullYear()} Sprocket.<br><a href="https://sprocket.media/" style="color:#B9F64A;text-decoration:none;">sprocket.media</a><br>${escape(footer)}</p>
</td></tr></table></td></tr></table></body></html>`};
}
export function notify(env,ctx,kind,to,name,detail=''){
 if(!env.RESEND_API_KEY||!env.EMAIL_FROM)return;
 const work=async()=>{try{const response=await fetch('https://api.resend.com/emails',{method:'POST',headers:{Authorization:`Bearer ${env.RESEND_API_KEY}`,'Content-Type':'application/json'},body:JSON.stringify({from:env.EMAIL_FROM,to:[to],...template(kind,name,detail)}),signal:AbortSignal.timeout(10000)});if(!response.ok)console.error('Sprocket email failed',kind,response.status);}catch{console.error('Sprocket email failed',kind);}};
 ctx.waitUntil(work());
}

export async function sendVerification(env,to,name,code){
 if(!env.RESEND_API_KEY||!env.EMAIL_FROM)throw Error('Email configuration missing');
 const first=String(name||'').trim().split(/\s+/)[0]||'there';
 const html=`<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark"><title>Verify your email — Sprocket.</title></head>
<body style="margin:0;background:#141913;color:#f3f6ef;font-family:Arial,Helvetica,sans-serif;-webkit-text-size-adjust:100%;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#141913"><tr><td align="center" style="padding:48px 24px;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:540px;text-align:left;"><tr><td>
<table role="presentation" cellspacing="0" cellpadding="0"><tr><td style="padding-right:10px;"><img src="https://app.sprocket.media/logo.png" width="48" height="43" alt="" style="display:block;border:0;"></td><td style="font-size:30px;font-weight:700;letter-spacing:-1.6px;color:#f3f6ef;">Sprocket<span style="color:#B9F64A;">.</span></td></tr></table>
<h1 style="font-size:38px;line-height:1.12;letter-spacing:-1.5px;margin:48px 0 24px;color:#f3f6ef;">Verify your email.</h1>
<div style="font-size:17px;line-height:1.65;color:#c5cec0;"><p style="margin:0 0 18px;">Hey ${escape(first)},</p><p style="margin:0 0 24px;">You're one step away from getting started with Sprocket<span style="color:#B9F64A;">.</span> Enter the code below on the registration page to verify your email address.</p></div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" bgcolor="#20291c" style="border:1px solid #35432e;border-radius:8px;padding:26px 12px;"><span style="font-size:38px;line-height:1.3;font-weight:bold;letter-spacing:8px;color:#B9F64A;font-family:Arial,Helvetica,sans-serif;">${escape(code)}</span></td></tr></table>
<p style="font-size:14px;line-height:1.6;color:#aab5a5;margin:14px 0 30px;">This code expires in 10 minutes and can only be used once.</p>
<p style="font-size:16px;line-height:1.65;color:#c5cec0;margin:0 0 24px;">If you didn't request this code, you can safely ignore this email.</p>
<p style="font-size:16px;line-height:1.65;color:#c5cec0;margin:30px 0 0;">See you soon,<br><strong style="color:#f3f6ef;">The Sprocket<span style="color:#B9F64A;">.</span> team</strong></p>
<p style="border-top:1px solid #30392b;padding-top:22px;margin:52px 0 0;font-size:12px;line-height:1.8;color:#aab5a5;">&copy; ${new Date().getUTCFullYear()} Sprocket.<br><a href="https://sprocket.media/" style="color:#B9F64A;text-decoration:none;">sprocket.media</a><br>You received this email because an account registration was requested using your email address.</p>
</td></tr></table></td></tr></table></body></html>`;
 const response=await fetch('https://api.resend.com/emails',{method:'POST',headers:{Authorization:`Bearer ${env.RESEND_API_KEY}`,'Content-Type':'application/json'},body:JSON.stringify({from:env.EMAIL_FROM,to:[to],subject:'Verify your email — Sprocket.',html,text:`Hey ${first}, your Sprocket. verification code is ${code}. It expires in 10 minutes. If you did not request it, ignore this email.`}),signal:AbortSignal.timeout(10000)});if(!response.ok)throw Error('Email delivery failed');
}
