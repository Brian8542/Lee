"""맥의 입력기를 바꾸고, 바꾸기 전 입력기 이름을 출력한다.

    python3 input_source.py ascii                     영문으로
    python3 input_source.py com.apple.keylayout.ABC   지정한 입력기로

입력기 함수는 메인 스레드에서만 불러야 해서 서버와 분리해 실행한다.
"""
import ctypes
import sys
from ctypes import POINTER, c_bool, c_char_p, c_int32, c_long, c_uint32, c_void_p

UTF8 = 0x08000100
FRAMEWORKS = "/System/Library/Frameworks/%s.framework/%s"


def load(framework, signatures):
    library = ctypes.CDLL(FRAMEWORKS % (framework, framework))
    for name, (result, *arguments) in signatures.items():
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return library


def main(target):
    hi = load("Carbon", {
        "TISCopyCurrentKeyboardInputSource": (c_void_p,),
        "TISCopyCurrentASCIICapableKeyboardInputSource": (c_void_p,),
        "TISGetInputSourceProperty": (c_void_p, c_void_p, c_void_p),
        "TISCreateInputSourceList": (c_void_p, c_void_p, c_bool),
        "TISSelectInputSource": (c_int32, c_void_p),
    })
    cf = load("CoreFoundation", {
        "CFStringGetCString": (c_bool, c_void_p, c_char_p, c_long, c_uint32),
        "CFStringCreateWithCString": (c_void_p, c_void_p, c_char_p, c_uint32),
        "CFDictionaryCreate": (c_void_p, c_void_p, POINTER(c_void_p), POINTER(c_void_p),
                               c_long, c_void_p, c_void_p),
        "CFArrayGetCount": (c_long, c_void_p),
        "CFArrayGetValueAtIndex": (c_void_p, c_void_p, c_long),
    })
    id_key = c_void_p.in_dll(hi, "kTISPropertyInputSourceID")

    def name(source):
        text = ctypes.create_string_buffer(256)
        cf.CFStringGetCString(hi.TISGetInputSourceProperty(source, id_key), text, 256, UTF8)
        return text.value.decode()

    before = name(hi.TISCopyCurrentKeyboardInputSource())
    if target == "ascii":
        source = hi.TISCopyCurrentASCIICapableKeyboardInputSource()
    else:
        wanted = cf.CFStringCreateWithCString(None, target.encode(), UTF8)
        query = cf.CFDictionaryCreate(
            None, (c_void_p * 1)(id_key.value), (c_void_p * 1)(wanted), 1,
            ctypes.addressof(c_void_p.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")),
            ctypes.addressof(c_void_p.in_dll(cf, "kCFTypeDictionaryValueCallBacks")))
        found = hi.TISCreateInputSourceList(query, False)
        if not found or not cf.CFArrayGetCount(found):
            sys.exit("Input source not found: " + target)
        source = cf.CFArrayGetValueAtIndex(found, 0)
    if name(source) != before and hi.TISSelectInputSource(source):
        sys.exit("Could not switch the input source")
    print(before)


if __name__ == "__main__":
    main(sys.argv[1])
