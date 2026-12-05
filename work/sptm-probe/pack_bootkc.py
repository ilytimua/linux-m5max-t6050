#!/usr/bin/env python3
"""Make a minimal one-entry BootKC-shaped m1n1 test image.

This is a local experiment. It is not a proven iBoot/SPTM packager.
"""
import struct, sys, uuid
from pathlib import Path

MH_MAGIC_64=0xfeedfacf; MH_FILESET=12; MH_EXECUTE=2
LC_SEGMENT_64=0x19; LC_UNIXTHREAD=5; LC_UUID=0x1b; LC_BUILD_VERSION=0x32
LC_FILESET_ENTRY=0x80000035; LC_DYLD_CHAINED_FIXUPS=0x80000034
PROT_R=1; PROT_RX=5; PROT_RW=3
ALIGN=0x4000

def seg(name, vm, vmsz, fo, fsz, prot):
    n=name.encode(); n=n+b'\0'*(16-len(n))
    return struct.pack('<II16sQQQQIIII',LC_SEGMENT_64,72,n,vm,vmsz,fo,fsz,prot,prot,0,0)

def fileset(vm, fo, name='com.apple.kernel'):
    raw=name.encode()+b'\0'; size=(32+len(raw)+7)&~7
    ent=struct.pack('<IIQQII',LC_FILESET_ENTRY,size,vm,fo,32,0)+raw
    return ent+b'\0'*(size-len(ent))

def main(src,dst):
    data=bytearray(Path(src).read_bytes())
    magic,ct,st,ft,ncmds,sz,flags,res=struct.unpack_from('<IIIIIIII',data,0)
    if magic!=MH_MAGIC_64 or ft!=MH_FILESET: raise SystemExit('input must be m1n1 MH_FILESET')
    cmds=[]; off=32; thread_cmd=None
    for _ in range(ncmds):
        c,cs=struct.unpack_from('<II',data,off); b=bytes(data[off:off+cs]);
        if c==LC_SEGMENT_64:
            name=b[8:24].rstrip(b'\0').decode()
            vm,vmsz,fo,fsz=struct.unpack_from('<QQQQ',b,24)
            if name=='_HDR': hdr=(vm,vmsz,fo,fsz,struct.unpack_from('<II',b,56))
            elif name=='TEXT': text=(vm,vmsz,fo,fsz,struct.unpack_from('<II',b,56))
            elif name=='RODA': ro=(vm,vmsz,fo,fsz,struct.unpack_from('<II',b,56))
            elif name=='DATA': rw=(vm,vmsz,fo,fsz,struct.unpack_from('<II',b,56))
        elif c==LC_UNIXTHREAD:
            thread_cmd=b
            pc=struct.unpack_from('<Q',b,16+32*8)[0]
        off+=cs
    hv,hvs,hfo,hfs,hp=hdr; tv,tvs,tfo,tfs,tp=text; rv,rvs,rfo,rfs,rp=ro; dv,dvs,dfo,dfs,dp=rw
    # The original linker lays out the reset vectors at the start of TEXT.
    boot_sz=0x8000
    if tfs < boot_sz or not (tv <= pc < tv+boot_sz): raise SystemExit('TEXT/entry not suitable for boot-exec split')
    # File offset 0x8000 is the standard single-kernel fileset-entry location.
    inner_off=0x8000; inner_vm=hv+0x8000
    data[inner_off:inner_off+0x8000]=bytes(0x8000)

    # First code page contains the reset vectors and m1n1 primary entry.
    boot=seg('__TEXT_BOOT_EXEC',tv,boot_sz,tfo,boot_sz,PROT_RX)
    maintext=seg('__TEXT_EXEC',tv+boot_sz,tvs-boot_sz,tfo+boot_sz,tfs-boot_sz,PROT_RX)
    text_hdr=seg('__TEXT',inner_vm,0x8000,inner_off,0x8000,PROT_R)
    datasp=seg('__DATA_SPTM',(dv+dvs+0x3fff)&~0x3fff,0x54000,0,0,PROT_RW)
    linkoff=len(data); fixup=struct.pack('<IIIIIII',0,0x20,0,0,0,1,0)+bytes(0x20-28)+struct.pack('<I',0)
    fixup+=bytes((-len(fixup))%8)
    # Add minimal root fileset metadata and outer load map.
    root_segments=[
        seg('__TEXT',hv,0x8000,0,0x8000,PROT_R),
        seg('__PRELINK_TEXT',inner_vm,0x8000,inner_off,0x8000,PROT_R),
        boot,maintext,
        seg('__DATA_CONST',rv,rvs,rfo,rfs,PROT_R),
        seg('__DATA',dv,dvs,dfo,dfs,PROT_RW),
        datasp,
        seg('__LINKEDIT',datasp_vm:=(struct.unpack_from('<Q',datasp,24)[0]+0x54000),0x4000,linkoff,len(fixup),PROT_R),
    ]
    # A tiny inner MH_EXECUTE describing the one kernel image.
    inner_cmds=[thread_cmd,struct.pack('<II16s',LC_UUID,24,uuid.uuid4().bytes),
        struct.pack('<IIIIII',LC_BUILD_VERSION,24,0,0,0,0),text_hdr,boot,maintext,
        seg('__DATA_CONST',rv,rvs,rfo,rfs,PROT_R),seg('__DATA',dv,dvs,dfo,dfs,PROT_RW),datasp]
    inner_blob=b''.join(inner_cmds); inner_hdr=struct.pack('<IIIIIIII',MH_MAGIC_64,ct,st,MH_EXECUTE,len(inner_cmds),len(inner_blob),0,0)
    inner_data=inner_hdr+inner_blob
    if len(inner_data)>0x8000: raise SystemExit('inner Mach-O header too large')
    data[inner_off:inner_off+len(inner_data)]=inner_data

    # Root header/load commands. Preserve entrypoint in the dedicated boot-exec segment.
    root=[struct.pack('<II16s',LC_UUID,24,uuid.uuid4().bytes),
        struct.pack('<IIIIII',LC_BUILD_VERSION,24,0,0,0,0),thread_cmd,
        struct.pack('<IIII',LC_DYLD_CHAINED_FIXUPS,16,linkoff,len(fixup)),
        *root_segments,fileset(inner_vm,inner_off)]
    root_blob=b''.join(root)
    root_hdr=struct.pack('<IIIIIIII',MH_MAGIC_64,ct,st,MH_FILESET,len(root),len(root_blob),flags,0)
    if 32+len(root_blob)>0x4000: raise SystemExit('outer Mach-O commands exceed 16 KB header window')
    data[:0x4000]=bytes(0x4000)
    data[:32]=root_hdr; data[32:32+len(root_blob)]=root_blob
    data.extend(fixup)
    Path(dst).write_bytes(data)
    print(f'wrote {dst} ({len(data):,} bytes)')
    print(f'entry={pc:#x} boot-exec=[{tv:#x},{tv+boot_sz:#x}) fileset=com.apple.kernel@{inner_off:#x}')

if __name__=='__main__': main(sys.argv[1],sys.argv[2])
