//! CurrentUser DPAPI. The interactive setup and SCM worker use the same Windows account.
use anyhow::{ensure, Result};
use base64::{engine::general_purpose::STANDARD, Engine};
use std::{ffi::c_void, ptr, slice};

pub const PREFIX: &str = "dpapi:v1:";

#[repr(C)]
struct Blob {
    size: u32,
    bytes: *mut u8,
}

#[link(name = "crypt32")]
extern "system" {
    fn CryptProtectData(
        input: *const Blob,
        description: *const u16,
        entropy: *const Blob,
        reserved: *mut c_void,
        prompt: *mut c_void,
        flags: u32,
        output: *mut Blob,
    ) -> i32;
    fn CryptUnprotectData(
        input: *const Blob,
        description: *mut *mut u16,
        entropy: *const Blob,
        reserved: *mut c_void,
        prompt: *mut c_void,
        flags: u32,
        output: *mut Blob,
    ) -> i32;
}

#[link(name = "kernel32")]
extern "system" {
    fn LocalFree(memory: *mut c_void) -> *mut c_void;
}

fn transform(bytes: &[u8], protect: bool) -> Result<Vec<u8>> {
    let input = Blob {
        size: bytes.len().try_into()?,
        bytes: bytes.as_ptr().cast_mut(),
    };
    let mut output = Blob {
        size: 0,
        bytes: ptr::null_mut(),
    };
    // DPAPI takes DATA_BLOB buffers by pointer and owns the result until LocalFree.
    let success = unsafe {
        if protect {
            CryptProtectData(
                &input,
                ptr::null(),
                ptr::null(),
                ptr::null_mut(),
                ptr::null_mut(),
                1, // CRYPTPROTECT_UI_FORBIDDEN, without LOCAL_MACHINE.
                &mut output,
            )
        } else {
            CryptUnprotectData(
                &input,
                ptr::null_mut(),
                ptr::null(),
                ptr::null_mut(),
                ptr::null_mut(),
                1,
                &mut output,
            )
        }
    };
    ensure!(
        success != 0 && !output.bytes.is_null(),
        "O Windows não abriu a credencial deste perfil. Use a conta que configurou o Escritura Sync."
    );
    let result = unsafe {
        let result = slice::from_raw_parts(output.bytes, output.size as usize).to_vec();
        if !protect {
            ptr::write_bytes(output.bytes, 0, output.size as usize);
        }
        LocalFree(output.bytes.cast());
        result
    };
    Ok(result)
}

pub fn seal(token: &str) -> Result<String> {
    Ok(format!(
        "{PREFIX}{}",
        STANDARD.encode(transform(token.as_bytes(), true)?)
    ))
}

pub fn open(token: String) -> Result<String> {
    if let Some(encoded) = token.strip_prefix(PREFIX) {
        return Ok(String::from_utf8(transform(
            &STANDARD.decode(encoded)?,
            false,
        )?)?);
    }
    Ok(token)
}
