// Compile as an x64 DLL with MSVC /O2 /EHsc /MT /std:c++17 and Windows 10 SDK 19041 or newer.
// Link with windowsapp.lib, d3d11.lib, dwmapi.lib and user32.lib.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <roapi.h>
#include <d3d11.h>
#include <dwmapi.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <memory>

using namespace winrt;
using namespace winrt::Windows::Graphics;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;
using DXGIInterfaceAccess = ::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess;
constexpr auto pixel_format = DirectXPixelFormat::B8G8R8A8UIntNormalized;
constexpr HRESULT temporarily_unavailable = S_FALSE;

struct Session {
    HWND window{};
    DWORD pid{};
    bool apartment = false;
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    com_ptr<ID3D11Texture2D> staging;
    IDirect3DDevice surface_device{nullptr};
    GraphicsCaptureItem item{nullptr};
    Direct3D11CaptureFramePool pool{nullptr};
    GraphicsCaptureSession capture{nullptr};
    SizeInt32 pool_size{};
    int64_t last_frame{};
    void close() noexcept {
        try { if (capture) capture.Close(); } catch (...) {}
        try { if (pool) pool.Close(); } catch (...) {}
    }
    bool valid_window() const {
        DWORD current{};
        return GetWindowThreadProcessId(window, &current) && current == pid && IsWindowVisible(window) && !IsIconic(window);
    }
};

// All calls including close must be made by the same worker thread.
extern "C" __declspec(dllexport) HRESULT wc_open(HWND window, DWORD pid, Session** result, int* stage) noexcept {
    *result = nullptr;
    std::unique_ptr<Session> s;
    bool initialized = false;
    try {
        *stage = 1;
        s = std::make_unique<Session>();
        s->window = window; s->pid = pid;
        if (!s->valid_window()) return temporarily_unavailable;
        auto hr = RoInitialize(RO_INIT_MULTITHREADED);
        if (hr != RPC_E_CHANGED_MODE) check_hresult(hr);
        initialized = SUCCEEDED(hr);
        *stage = 2;
        if (!GraphicsCaptureSession::IsSupported()) throw hresult_not_implemented();
        *stage = 3;
        auto interop = get_activation_factory<GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
        check_hresult(interop->CreateForWindow(window, guid_of<GraphicsCaptureItem>(), put_abi(s->item)));
        *stage = 4;
        check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,D3D11_CREATE_DEVICE_BGRA_SUPPORT,
            nullptr,0,D3D11_SDK_VERSION,s->device.put(),nullptr,s->context.put()));
        auto dxgi = s->device.as<IDXGIDevice>();
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dxgi.get(), reinterpret_cast<::IInspectable**>(put_abi(s->surface_device))));
        *stage = 5;
        s->pool_size = s->item.Size();
        s->pool = Direct3D11CaptureFramePool::CreateFreeThreaded(s->surface_device, pixel_format, 2, s->pool_size);
        s->capture = s->pool.CreateCaptureSession(s->item);
        try { s->capture.IsCursorCaptureEnabled(false); } catch (hresult_no_interface const&) {}
        *stage = 6;
        s->capture.StartCapture();
        s->apartment = initialized;
        *result = s.release();
        return S_OK;
    } catch (...) {
        auto hr = to_hresult();
        if (s) s->close();
        s.reset();
        if (initialized) RoUninitialize();
        return hr;
    }
}

struct ClientArea { RECT client, outer; POINT origin; };
static bool bounds(HWND window, ClientArea& area) {
    area.origin = {};
    return GetClientRect(window, &area.client) && ClientToScreen(window, &area.origin)
        && SUCCEEDED(DwmGetWindowAttribute(window, DWMWA_EXTENDED_FRAME_BOUNDS, &area.outer, sizeof(RECT)));
}

static int64_t timestamp() {
    LARGE_INTEGER count{}, freq{};
    QueryPerformanceCounter(&count); QueryPerformanceFrequency(&freq);
    return static_cast<int64_t>(static_cast<double>(count.QuadPart) * 10000000.0/freq.QuadPart);
}

extern "C" __declspec(dllexport) HRESULT wc_frame(Session* s, uint32_t* bgra, int* dims, int* stage) noexcept {
    try {
        *stage = 7;
        if (!s->valid_window()) return temporarily_unavailable;
        const auto start = timestamp();
        while (timestamp()-start < 10000000) {
            if (!s->valid_window()) return temporarily_unavailable;
            auto frame = s->pool.TryGetNextFrame();
            if (!frame) { Sleep(8); continue; }
            // QPC timestamp of the composition, in 100-nanosecond units.
            auto stamp = frame.SystemRelativeTime().count();
            if (stamp < start || stamp <= s->last_frame) continue;
            *stage = 8;
            auto size = frame.ContentSize();
            if (size.Width < 32 || size.Height < 32) return temporarily_unavailable;
            if (size.Width != s->pool_size.Width || size.Height != s->pool_size.Height) {
                frame.Close(); s->staging = nullptr; s->pool_size = size;
                s->pool.Recreate(s->surface_device,pixel_format,2,size);
                return temporarily_unavailable;
            }
            ClientArea area{};
            if (!bounds(s->window,area)) return temporarily_unavailable;
            int w=area.client.right, h=area.client.bottom;
            int left=area.origin.x-area.outer.left, top=area.origin.y-area.outer.top;
            if (size.Width==w && size.Height==h) { left=0; top=0; }
            else if (size.Width!=area.outer.right-area.outer.left || size.Height!=area.outer.bottom-area.outer.top)
                return temporarily_unavailable;
            if (w<32 || h<32 || left<0 || top<0 || left+w>size.Width || top+h>size.Height) return temporarily_unavailable;
            auto access = frame.Surface().as<DXGIInterfaceAccess>();
            com_ptr<ID3D11Texture2D> texture;
            check_hresult(access->GetInterface(guid_of<ID3D11Texture2D>(),texture.put_void()));
            D3D11_TEXTURE2D_DESC desc{}; texture->GetDesc(&desc);
            if (desc.Width<(unsigned)size.Width || desc.Height<(unsigned)size.Height || desc.Format!=DXGI_FORMAT_B8G8R8A8_UNORM)
                return temporarily_unavailable;
            if (!s->staging) {
                desc.Usage=D3D11_USAGE_STAGING; desc.BindFlags=0; desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ; desc.MiscFlags=0;
                check_hresult(s->device->CreateTexture2D(&desc,nullptr,s->staging.put()));
            }
            *stage = 9;
            s->context->CopyResource(s->staging.get(),texture.get());
            D3D11_MAPPED_SUBRESOURCE map{};
            check_hresult(s->context->Map(s->staging.get(),0,D3D11_MAP_READ,0,&map));
            double scale=std::min({1.,1280./w,720./h});
            int ow=std::max(1,int(w*scale)), oh=std::max(1,int(h*scale));
            for (int y=0;y<oh;++y) {
                auto row=reinterpret_cast<uint32_t const*>(static_cast<unsigned char const*>(map.pData)+(top+y*h/oh)*map.RowPitch);
                for (int x=0;x<ow;++x) bgra[y*ow+x]=row[left+x*w/ow];
            }
            s->context->Unmap(s->staging.get(),0);
            ClientArea end{};
            if (!s->valid_window() || !bounds(s->window,end) || !EqualRect(&area.client,&end.client)
                || !EqualRect(&area.outer,&end.outer) || area.origin.x!=end.origin.x || area.origin.y!=end.origin.y)
                return temporarily_unavailable;
            dims[0]=w; dims[1]=h; dims[2]=ow; dims[3]=oh; s->last_frame=stamp;
            return S_OK;
        }
        return temporarily_unavailable;
    } catch (...) { return to_hresult(); }
}

extern "C" __declspec(dllexport) void wc_close(Session* s) noexcept {
    if (!s) return;
    bool uninit = s->apartment;
    s->close(); delete s;
    if (uninit) RoUninitialize();
}
