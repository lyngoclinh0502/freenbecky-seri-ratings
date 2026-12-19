# v1.4 — hồ sơ vận hành và khôi phục

**NOT READY.** Không triển khai khi chưa được chủ dự án phê duyệt. Mốc đối chiếu ngày 19/12/2026 là đầu nhánh main `1f2751dc91bf30da0159430dc96554fc9dd0b062`. Cần xác nhận SHA đang phục vụ trên Pages trong Deployments. Git không chứng minh phiên bản đang phục vụ.

## Điều kiện trước khi phát hành

1. Mở Actions → Rating Acceptance Test, chọn hai run riêng từ push staging. Đối chiếu SHA, ID, start/end Bangkok, link, 16 dòng trong live.json, HTTP, identity, votes, rating, method và hash trước/sau trong artifact live-audit. Không tính job skipped, không tính kết quả Cloud thay cho Actions. Tải cả staging-preview, xem cảnh báo deprecated, log WebKit và Chromium. Yêu cầu 16/16 ở hai lần. Khi sửa logic sau lần kiểm tra, kiểm tra lại bản sẽ phát hành.
2. Xác nhận Issues bật, Actions được ghi Issues và nội dung trên main, quyền OIDC/Pages đúng môi trường. Xác nhận tài khoản owner nhận thông báo. Chỉ sau phê duyệt riêng, mở một Issue TEST, kiểm tra thông báo và phục hồi rồi đóng. Không đưa bí mật hoặc phản hồi HTTP thô vào Issue.
3. Kiểm tra giới hạn lưu artifact ít nhất 30 ngày và dung lượng. Xác nhận Pages phục vụ đúng đường dẫn /rating/, tên miền và nội dung gốc. Quy trình cũ tạo trang chuyển hướng ở gốc, vì vậy không triển khai nếu Pages còn phục vụ nội dung khác chưa được bảo toàn. Kiểm tra quy tắc bảo vệ nhánh, quyền bot, khóa môi trường và tính hợp lệ của phiên bản Actions. Các action chính thức dùng tag major có thể thay đổi. Đối chiếu SHA bất biến với nguồn chính thức trước production. Không có token bổ sung.
4. Đối chiếu điều khoản nguồn trước khi đăng lại công khai. Không suy diễn quyền tái xuất bản từ robots.txt hay HTTP 200. Sapphic Garden không chặn đường dẫn series-rating trong robots.txt, chưa xác minh giấy phép đăng lại. [BLGLFlix](https://blglflix.com/terms-and-conditions/) giới hạn mục đích cá nhân phi thương mại và cấm thu thập quy mô lớn. [MyDramaList](https://mydramalist.com/terms) giới hạn việc sao chép và phân phối. Xác nhận quyền cần thiết trước khi phát hành. [IMDb](https://datasets.imdbws.com/) cung cấp tệp phi thương mại. Information courtesy of IMDb (https://www.imdb.com). Không thu thập HTML IMDb. Last-Modified là metadata của tệp, không phải giờ từng người bỏ phiếu. Xác nhận văn bản attribution và giấy phép phù hợp với trang công khai.
5. Ngưỡng xem xét nội bộ là chênh lệch từ 1,5 điểm đối với trang web. Chờ lần đọc độc lập trùng khớp cách ít nhất 60 phút. Đây là biện pháp giảm nhầm lẫn, vẫn có rủi ro lỗi parser lặp lại. IMDb dùng ánh xạ ID chính thức. Nếu lỗi, xem logs đã lọc và kiểm chứng bằng tay trước khi thay đổi bộ trích xuất.

## Chỉ sau khi được duyệt

- Chọn thời điểm không trùng lịch 09:15, 12:00 và 13:15 Bangkok. Chờ mọi run đang chạy kết thúc. Fetch lại main và staging. Lưu git archive của SHA main thực tế, bản data.json riêng, SHA-256, số ngày và từng cặp ngày/ID/điểm. Giữ cả bản artifact Pages tốt gần nhất ở nơi riêng tư.
- Chạy git merge-tree --write-tree với hai SHA vừa fetch, kiểm tra xung đột, đối chiếu data.json trong tree kết quả với main vừa sao lưu. Bắt buộc lấy dữ liệu mới nhất từ main nếu đã phát sinh lịch sử. Không dùng data.json cũ trên staging. Nếu main đổi trong lúc duyệt, thực hiện lại. Không force push.
- Sau phê duyệt, xem xét PR và hợp nhất theo quy tắc repo. Không còn auto-deploy từ push. Chạy Daily Rating Update thủ công trên main đúng một lần. Xác nhận artifact trước cập nhật, ngày Bangkok, thời gian xác minh, coverage, diff lịch sử, SHA được ghi, bước Pages và thông báo. Job ghi dữ liệu dừng khi main đi trước, không tự giải quyết xung đột.
- Kiểm tra HTTPS, chuyển hướng, trang gốc, /rating/ và /rating/data.json, hash bản đã phát hành, đủ 16 liên kết, Copy/Share, lịch sử và mobile. Không nhấn RATE. Theo dõi đủ một chu kỳ ba lịch và xác nhận không có cảnh báo sai. Nếu workflow đến trễ, watchdog dùng tên run gắn lịch, không suy luận lịch từ created_at. Watchdog phụ thuộc GitHub và không xác nhận được chính nội dung HTTPS.
- Giám sát ngoài đề xuất là gói miễn phí UptimeRobot cho HTTPS và kiểm tra từ khóa nếu gói hiện hành hỗ trợ. Kiểm tra độ mới JSON cần dịch vụ chạy mã độc lập, ví dụ Cloudflare Workers Cron trong hạn mức miễn phí. Chưa đăng ký hoặc tích hợp.

## Rollback khi có sự cố sau phát hành

1. Tạm ngưng lịch cập nhật khi được phép, dừng các lần triển khai đang chờ, lưu SHA và dữ liệu mới nhất kể cả bản lỗi. Không reset cả nhánh.
2. Nếu lỗi mã, tạo PR khôi phục các tệp mã và workflow v1.3 từ SHA tốt đã lưu. Giữ nguyên data.json mới nhất đã xác minh. Workflow v1.3 tự chạy khi push, vì vậy phải kiểm soát trigger trước khi khôi phục. Chỉ tái xuất bản tệp tĩnh sau kiểm tra, không chạy trình cập nhật lỗi.
3. Nếu lỗi dữ liệu, tạo thư mục cô lập có bản sao data.json hiện tại. Chạy trình v1.4 từ đường dẫn tuyệt đối với --rollback /path/to/good.json. Giữ bản gốc riêng. Hàm rollback giữ hợp lịch sử theo ngày và ID, ưu tiên điểm hiện có khi xung đột. Đối chiếu từng giá trị xung đột với bản xác minh, đặc biệt khi chính lịch sử bị lỗi. Nếu JSON không đọc được, lấy bản nguyên vẹn từ Git hoặc artifact rồi đối chiếu các điểm mới hơn từ các bản khác trước khi chấp nhận.
4. Kiểm thử lại giao diện, hash, số ngày, số mẫu và các mốc Last verified. Sau khi được duyệt, xuất bản lại và xác minh HTTPS. Chỉ bật lại lịch khi nguyên nhân đã được sửa.

## Chi phí ước tính cho 30 ngày

Linux tiêu chuẩn, 60 lần daily/retry, 60 job deploy, 60 job thông báo và 30 job watchdog. Nếu cập nhật dùng 2–4 phút, mỗi job còn lại 1 phút tính tròn, khoảng 270–390 phút/tháng. Hai push staging thêm khoảng 10–20 phút nếu mỗi cặp job dùng 5–10 phút. Tính theo job, chưa gồm chạy lại do lỗi. Với backup 5–10 KB mỗi bản, 60 bản khoảng 0,3–0,6 MB. Pages giữ khoảng một ngày theo mặc định, hai gói bằng chứng hai trình duyệt ước khoảng 10–15 MB trong 14 ngày. Kích thước tăng theo lịch sử và số push. Chưa xác minh loại repository, quota hay hóa đơn. Không mua dịch vụ.
