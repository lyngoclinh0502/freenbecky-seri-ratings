# v1.4 — hồ sơ vận hành và khôi phục

**NOT READY.** Không triển khai khi chưa được chủ dự án phê duyệt. Mốc đối chiếu ngày 19/12/2026 là đầu nhánh main `1f2751dc91bf30da0159430dc96554fc9dd0b062`. Cần xác nhận SHA đang phục vụ trên Pages trong Deployments. Git không chứng minh phiên bản đang phục vụ.

## Checklist trước khi phát hành

- [ ] Ghi SHA đang phục vụ từ Pages, SHA mới nhất của hai nhánh và SHA cần phê duyệt. So sánh lại nếu có thay đổi.
- [ ] Mở Rating Acceptance Test cho đúng commit staging. Bước Verify official Action releases phải đối chiếu thành công tag với SHA và runtime của cả sáu Action. Kiểm tra cả Annotations và phần Set up job để tìm cảnh báo ngừng hỗ trợ, kể cả khi job thành công.
- [ ] Đối chiếu hai run độc lập có Live Audit thành công sau khi sửa engine. Tải artifact live-audit, kiểm tra ID, thời gian Bangkok, 16 URL, nguồn, HTTP, identity, votes, rating, lỗi, SHA-256 trước và sau. Job skipped hoặc kết quả mô phỏng không đáp ứng điều kiện này.
- [ ] Xem log Acceptance Test, tải staging-preview. `chromium.json` và `webkit.json` của bản mới phải ghi đúng engine, phiên bản, ba chiều rộng 1440/390/320 và 24 ảnh riêng cho mỗi engine. Kiểm tra ảnh và kết quả unit test. Clipboard và Share được mô phỏng.
- [x] **Admin Notification Test PASS** theo xác nhận của chủ dự án. [Run 50501561677](https://github.com/lyngoclinh0502/freenbecky-seri-ratings/actions/runs/50501561677) đã mở [Issue TEST duy nhất #1](https://github.com/lyngoclinh0502/freenbecky-seri-ratings/issues/1). Chủ dự án đã nhận mention tại GitHub Notifications. Nếu Issue còn mở, chọn **Close as completed**. Không tạo thêm hoặc chạy lại workflow thử. Luồng sự cố và phục hồi tự động được kiểm thử riêng bằng mô phỏng.
- [x] Chủ dự án đã xác nhận DNS check successful và bật Enforce HTTPS cho freenbeckysupport.com. Vẫn cần đối chiếu bản đang phục vụ khi duyệt.
- [ ] Xác nhận quyền thu thập và đăng lại công khai cho cả bốn nguồn theo bảng dưới. Nếu thiếu căn cứ, dừng lại và xin quyết định của chủ dự án.
- [ ] Xác nhận lưu backup ít nhất 30 ngày, quyền ghi snapshot trên main, Issues, OIDC và Pages. Kiểm tra Pages phục vụ đúng tên miền, đường dẫn /rating/ và nội dung gốc. Quy trình hiện có tạo redirect ở gốc. Dừng nếu có nội dung khác cần bảo toàn.
- [ ] Có phê duyệt rõ ràng của chủ dự án trước khi merge hoặc deploy.

## Đọc kết quả Live Audit

[Run 50502273542](https://github.com/lyngoclinh0502/freenbecky-seri-ratings/actions/runs/50502273542/job/155828091800) trên `3a1cb27` đạt kiểm tra SHA và Acceptance nhưng Live Audit **FAIL 0/16** theo đối chiếu độc lập. Ba mục BLGLFlix lỗi mạng, 13 mục hết thời gian. Không dùng run này để nghiệm thu engine mới.

Kiểm tra riêng hai run sau sửa. Trong `live.json`, đối chiếu `commit`, `run`, `before`, `after`, thời điểm và đủ 16 kết quả. Bốn ID IMDb dùng chung một lần đọc tệp cho mỗi lượt. Kiểm tra `trace` theo lượt, giới hạn, thời gian sử dụng, loại lỗi và lần thăm dò. Nếu lỗi mạng liên tiếp, chỉ nền tảng đó được tạm ngắt. Mục chưa gọi do ngắt có `attempts=0` và vẫn phải tính FAIL. Nếu một nền tảng bị lỗi, đối chiếu ba nền tảng còn lại để phát hiện lỗi hết thời gian dây chuyền. Không coi việc cô lập lỗi thành công là thay thế cho 16/16.

## Xác minh điểm và thời gian

Tất cả nguồn, kể cả IMDb, áp dụng ngưỡng tăng hoặc giảm từ 1,5 điểm. Job ghi dấu nhận dạng của phim và điểm cùng giờ quan sát đầu tiên vào `items[key].review` trong data.json. Git phải lưu thành công snapshot để job sau nhận được trạng thái. Không lưu điểm ứng viên vào lịch sử hay thay giờ xác minh khi đang chờ. Audit chỉ đọc nên không tích lũy trạng thái.

Lần đọc cùng giá trị sau ít nhất 60 phút mới xác nhận. Lần đọc sớm hoặc mất mạng không đặt lại đồng hồ. Đổi sang ứng viên bất thường khác sẽ bắt đầu lại. Giá trị hợp lệ trở lại dưới ngưỡng được xử lý bình thường. Lần 09:15 và 12:00 Bangkok cách nhau 165 phút. Nếu lần đầu thực tế sau 11:00 và retry đúng trưa, giữ chờ tới lần kiểm tra hợp lệ tiếp theo. Không có lịch tự động mới sau 12:00. Hai lần đọc trùng có thể cùng phản ánh một tệp IMDb hoặc cùng lỗi trích xuất.

## Phạm vi sử dụng dữ liệu

| Nguồn và tài liệu | Thu thập | Đăng lại điểm và lịch sử |
|---|---|---|
| [Sapphic Garden](https://sapphicgarden.com/privacy-policy/) · [robots.txt](https://sapphicgarden.com/robots.txt) | Không thấy chặn /series-rating/ trong quy tắc chung. Chính sách riêng tư nói về dữ liệu cá nhân. | Chưa xác định giấy phép. [Liên hệ nhà cung cấp](https://sapphicgarden.com/contact/) trước khi dựa vào quyền đăng lại. |
| [BLGLFlix, mục 3 và 8](https://blglflix.com/terms-and-conditions/) | Cá nhân, phi thương mại. Cấm thu thập quy mô lớn, gây gián đoạn hoặc né biện pháp kỹ thuật. | Cho phép trích đoạn ngắn kèm liên kết. Hạn chế sao chép và tái xuất bản nội dung được bảo hộ. Chưa có xác nhận ngoại lệ áp dụng cho chuỗi fan score hằng ngày. |
| [MyDramaList, Website Access và sở hữu trí tuệ](https://mydramalist.com/terms) | Quyền sử dụng cá nhân, phi thương mại. Văn bản yêu cầu cho phép trước bằng văn bản khi sao chép, tải hoặc phân phối nội dung, trừ ngoại lệ nêu rõ. | Có giới hạn với nội dung và tập hợp dữ liệu của nền tảng. Chưa có căn cứ áp dụng giấy phép của nội dung do người dùng đăng cho điểm tổng hợp. Cần xác nhận bằng văn bản. |
| [IMDb dataset](https://datasets.imdbws.com/) · [Conditions of Use](https://www.imdb.com/conditions/) | Chỉ dùng tệp chính thức cho mục đích phi thương mại. Không tự động thu thập HTML IMDb. | Chưa xác minh quyền tái phân phối lên website công khai. Cần đối chiếu [điều khoản dataset](https://developer.imdb.com/non-commercial-datasets/) và câu ghi nguồn bắt buộc. Last-Modified là metadata của tệp. |

Đây là đánh giá phạm vi tài liệu đã đọc. HTTP 200, robots.txt và việc gắn liên kết không tự cấp quyền xuất bản.

## Chỉ sau khi được duyệt

- Chọn thời điểm không trùng lịch 09:15, 12:00 và 13:15 Bangkok. Chờ mọi run đang chạy kết thúc. Fetch lại main và staging. Lưu git archive của SHA main thực tế, bản data.json riêng, SHA-256, số ngày và từng cặp ngày/ID/điểm. Giữ cả bản artifact Pages tốt gần nhất ở nơi riêng tư.
- Chạy git merge-tree --write-tree với hai SHA vừa fetch, kiểm tra xung đột, đối chiếu data.json trong tree kết quả với main vừa sao lưu. Bắt buộc lấy dữ liệu mới nhất từ main nếu đã phát sinh lịch sử. Không dùng data.json cũ trên staging. Nếu main đổi trong lúc duyệt, thực hiện lại. Không force push.
- Sau phê duyệt, xem xét PR và hợp nhất theo quy tắc repo. Không còn auto-deploy từ push. Chạy Daily Rating Update thủ công trên main đúng một lần. Xác nhận artifact trước cập nhật, ngày Bangkok, thời gian xác minh, coverage, diff lịch sử, SHA được ghi, bước Pages và thông báo. Job ghi dữ liệu dừng khi main đi trước, không tự giải quyết xung đột.
- Kiểm tra HTTPS, chuyển hướng, trang gốc, /rating/ và /rating/data.json, hash bản đã phát hành, đủ 16 liên kết, Copy/Share, lịch sử và mobile. Không nhấn RATE. Theo dõi đủ một chu kỳ ba lịch và xác nhận không có cảnh báo sai. Nếu workflow đến trễ, watchdog dùng tên run gắn lịch, không suy luận lịch từ created_at. Watchdog phụ thuộc GitHub và không xác nhận được chính nội dung HTTPS.

## Rollback khi có sự cố sau phát hành

1. Tạm ngưng lịch cập nhật khi được phép, dừng các lần triển khai đang chờ, lưu SHA và dữ liệu mới nhất kể cả bản lỗi. Không reset cả nhánh.
2. Nếu lỗi mã, tạo PR khôi phục các tệp mã và workflow v1.3 từ SHA tốt đã lưu. Giữ nguyên data.json mới nhất đã xác minh. Workflow v1.3 tự chạy khi push, vì vậy phải kiểm soát trigger trước khi khôi phục. Chỉ tái xuất bản tệp tĩnh sau kiểm tra, không chạy trình cập nhật lỗi.
3. Nếu lỗi dữ liệu, tạo thư mục cô lập có bản sao data.json hiện tại. Chạy trình v1.4 từ đường dẫn tuyệt đối với --rollback /path/to/good.json. Giữ bản gốc riêng. Hàm rollback giữ hợp lịch sử theo ngày và ID, ưu tiên điểm hiện có khi xung đột. Đối chiếu từng giá trị xung đột với bản xác minh, đặc biệt khi chính lịch sử bị lỗi. Nếu JSON không đọc được, lấy bản nguyên vẹn từ Git hoặc artifact rồi đối chiếu các điểm mới hơn từ các bản khác trước khi chấp nhận.
4. Kiểm thử lại giao diện, hash, số ngày, số mẫu và các mốc Last verified. Sau khi được duyệt, xuất bản lại và xác minh HTTPS. Chỉ bật lại lịch khi nguyên nhân đã được sửa.

## Chi phí ước tính cho 30 ngày

Linux tiêu chuẩn, 60 lần daily/retry, 60 job deploy, 60 job thông báo và 30 job watchdog. Nếu cập nhật dùng 2–4 phút, mỗi job còn lại 1 phút tính tròn, khoảng 270–390 phút/tháng. Hai push staging thêm khoảng 12–22 phút nếu mỗi cặp job dùng 5–10 phút và job đối chiếu SHA dùng 1 phút. Tính theo job, chưa gồm chạy lại do lỗi. Với backup 5–10 KB mỗi bản, 60 bản khoảng 0,3–0,6 MB. Pages giữ khoảng một ngày theo mặc định, hai gói bằng chứng hai trình duyệt ước khoảng 10–15 MB trong 14 ngày. Kích thước tăng theo lịch sử và số push. Chưa xác minh loại repository, quota hay hóa đơn. Không mua dịch vụ.
